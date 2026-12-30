"""Build an independent, portable DuckDB snapshot from the active editions."""

import csv
from pathlib import Path
import os
import shutil
from tempfile import TemporaryDirectory

import duckdb

from .agents import latest
from .synthesis import digest, require


def build(root):
    syn, sm = latest(root / "full_review/synthesis")
    br, bm = latest(root / "national")
    env, em = latest(br / "landscape")
    country, cm = latest(br / "brazil")
    require(
        bm["source"] == digest(syn / "manifest.json")
        and em["source"] == cm["source"] == bm["files"]["br.json"],
        "edições incompatíveis",
    )
    sources = [
        ("auditoria", syn, sm, ["matrix", "trace", "benchmarks"]),
        (
            "territorio",
            br,
            bm,
            [
                "documents",
                "points",
                "observations",
                "annual",
                "sigef",
                "parcel_fires",
                "identifiers",
            ],
        ),
        (
            "ambiente",
            env,
            em,
            [
                "annual",
                "agreement",
                "batches",
                "car_points",
                "prodes",
                "water",
                "residual",
            ],
        ),
        ("brasil", country, cm, ["municipios", "resumo", "controle"]),
    ]
    extra = root / "expansion"
    if (extra / "inputs.json").is_file():
        from .expansion import produce

        produce(root)
        tables = [
            "anual",
            "chuva",
            "contrastes",
            "mapbiomas",
            "municipios",
            "proximidade",
            "zonas",
        ]
        sources.append(
            (
                "geo",
                extra,
                {"files": {k + ".csv": digest(extra / (k + ".csv")) for k in tables}},
                tables,
            )
        )
    target = root / "consolidado.duckdb"
    with TemporaryDirectory(dir=root) as tmp:
        dbpath = Path(tmp) / target.name
        shutil.copyfile(root / "rtrs.duckdb", dbpath)
        with duckdb.connect(str(dbpath)) as db:
            db.execute("SET threads=2")
            db.execute("SET memory_limit='512MB'")
            db.execute(
                "CREATE TABLE catalogo(esquema VARCHAR,tabela VARCHAR,linhas BIGINT,edicao VARCHAR,sha256 VARCHAR)"
            )
            for schema, folder, meta, tables in sources:
                db.execute(f"CREATE SCHEMA {schema}")
                for name in tables:
                    p = folder / (name + ".csv")
                    sha = digest(p)
                    require(sha == meta["files"][p.name], f"entrada alterada {name}")
                    # Preserve codes and text that resemble dates or numbers.
                    with p.open(encoding="utf-8-sig", newline="") as f:
                        columns = next(csv.reader(f))
                    ids = {
                        "ibge",
                        "indicator",
                        "indicators",
                        "criterion",
                        "version",
                        "uf",
                        "pdf",
                        "page",
                        "event_id",
                        "source_id",
                        "unit",
                        "id",
                        "value",
                        "name",
                        "key",
                        "scope",
                        "block",
                        "year_hint",
                        "point",
                        "car",
                        "symbol",
                    }
                    types = {c: "VARCHAR" for c in columns if c in ids}
                    extra = ", types=" + str(types) if types else ""
                    # Column names in types originate exclusively from the allowlist.
                    db.execute(
                        f"""CREATE TABLE {schema}.{name} AS SELECT * FROM read_csv(?, header=true, delim=',', sample_size=-1, auto_type_candidates=['BOOLEAN','BIGINT','DOUBLE','VARCHAR']{extra})""",
                        [str(p)],
                    )
                    count = db.execute(
                        f"SELECT count(*) FROM {schema}.{name}"
                    ).fetchone()[0]
                    db.execute(
                        "INSERT INTO catalogo VALUES (?,?,?,?,?)",
                        [schema, name, count, folder.name, sha],
                    )
            db.execute("""CREATE VIEW auditoria.saldos AS
                SELECT year,version,criterion,count(*) AS total,
                count(*) FILTER (WHERE status='C') AS conformes,
                count(*) FILTER (WHERE status='NC') AS nc,
                count(*) FILTER (WHERE status='SE') AS sem_evidencia,
                count(*) FILTER (WHERE status='NA') AS nao_aplicavel,
                round(100.0*avg(CASE WHEN status='C' THEN 1 WHEN status IN ('SE','NC') THEN -1 END),4) AS saldo
                FROM auditoria.matrix GROUP BY ALL""")
            db.execute(
                """CREATE VIEW brasil.sem_ponto AS SELECT * FROM brasil.municipios WHERE tonnes>0 AND points=0"""
            )
            db.execute("""CREATE VIEW ambiente.por_recorte AS SELECT layer,id,max(ha) ha,sum(fires) focos,
                count(*) FILTER (WHERE loss_ha>0) anos_prodes,count(*) FILTER (WHERE interior_ha>0) anos_interior
                FROM ambiente.annual GROUP BY ALL""")
            for table, keys in [
                ("brasil.municipios", "ibge,year"),
                ("ambiente.annual", "id,year"),
                ("auditoria.matrix", "unit,criterion"),
                ("territorio.points", "point"),
            ]:
                require(
                    db.execute(
                        f"SELECT count(*)=count(distinct ({keys})) FROM {table}"
                    ).fetchone()[0],
                    f"chave duplicada {table}",
                )
            require(
                not db.execute(
                    """SELECT year,sum(tonnes) FROM brasil.municipios GROUP BY year EXCEPT SELECT year,tonnes FROM brasil.resumo WHERE uf='BR'"""
                ).fetchall(),
                "total de produção divergente",
            )
            require(
                dict(
                    db.execute(
                        "SELECT status,count(*) FROM auditoria.matrix GROUP BY status"
                    ).fetchall()
                )
                == {k: v for k, v in sm["states"].items() if v},
                "estados divergentes",
            )
            db.execute("CHECKPOINT")
        os.replace(dbpath, target)
    return target
