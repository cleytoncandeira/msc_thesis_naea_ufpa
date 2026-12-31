"""Painel autônomo: resultados documentais consolidados e camadas geográficas."""

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from . import branches, car, declarations, farms, geodata, municipal, satellite, study, water
from .integrity import digest, latest, require

CONFRONT = Path(__file__).with_name("confronto.html")
COLUMNS = dict(
    group="grupo",
    certificate="certificado",
    year="ano",
    farm="fazenda",
    report="relatorio",
    location="localizacao",
    coordinates="coordenada",
    verdict_4_4="relatorio_sobre_desmatamento",
    satellite_4_4="ha_desmatados",
    verdict_4_2="relatorio_sobre_fogo",
    verdict_5_1="veredito_5_1_agua",
    satellite_4_2="focos_de_calor",
    declared_members="membros_declarados",
    names_read="nomes_lidos",
    located="localizadas",
    with_car="com_car",
    area_check="area_confere",
    reason="motivo_da_perda",
)
TEMPLATE = Path(__file__).with_name("panel.html")
SEED, DRAWS = 42, 4000
TOP_GROUPS = 10


def table(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def interval(c, nc):
    """IC 95% do saldo observado por reamostragem de auditorias."""
    c, nc = np.asarray(c, float), np.asarray(nc, float)
    if len(c) < 2:
        return None
    pick = np.random.default_rng(SEED).integers(0, len(c), (DRAWS, len(c)))
    total = (c + nc)[pick].sum(1)
    score = 100 * (c - nc)[pick].sum(1)[total > 0] / total[total > 0]
    return [round(float(v), 2) for v in np.percentile(score, [2.5, 97.5])]


def documentary(edition):
    folder, manifest = latest(edition / "results")
    for name, expected in manifest["files"].items():
        require(digest(folder / name) == expected, "resultado alterado · " + name)
    summary = json.loads((folder / "summary.json").read_bytes())
    unique = [a for a in table(folder / "audits.csv") if not a["duplicate_of"]]
    years = table(folder / "by_year.csv")
    for y in years:
        sub = [a for a in unique if (a["year"], a["version"]) == (y["year"], y["version"])]
        y["ci"] = interval([a["C"] for a in sub], [a["NC"] for a in sub])
    summary["ci"] = interval([a["C"] for a in unique], [a["NC"] for a in unique])
    return {
        "summary": summary,
        "years": years,
        "criteria": table(folder / "criteria.csv"),
        # Só os maiores grupos: a cauda contém nomes de produtores individuais.
        "groups": table(folder / "groups.csv")[:TOP_GROUPS],
        "sensitivity": table(folder / "sensitivity.csv"),
        "checks": table(folder / "checks.csv"),
        "edition": folder.name,
    }


def corpus(edition):
    """Acervo inteiro, se já calculado com --corpus. Sem nomes: só agregados."""
    pointer = edition / "corpus/LATEST"
    if not pointer.is_file():
        return None
    folder = edition / "corpus" / pointer.read_text(encoding="utf-8").strip()
    return {
        "summary": json.loads((folder / "summary.json").read_bytes()),
        "years": table(folder / "by_year.csv"),
        "criteria": table(folder / "criteria.csv"),
    }


def geo_summary(checks):
    out = {}
    for c in checks:
        v = out.setdefault(c["variable"], dict(variable=c["variable"], n=0, max_pct=0.0, max_abs=0.0))
        v["n"] += 1
        v["max_pct"] = max(v["max_pct"], c["difference_pct"])
        v["max_abs"] = round(max(v["max_abs"], abs(c["recomputed"] - c["previous"])), 2)
    for v in out.values():
        # PRODES muda de método (varredura x interseção vetorial); o resto é exato.
        limit = 2.0 if v["variable"] == "prodes_ha" else 0.01
        v["status"] = "ok" if v["max_abs"] <= limit else "falha"
    return list(out.values())


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def build(dest, edition, source):
    geo, geo_checks = geodata.build(dest, edition)
    checks = geo_summary(geo_checks)
    require(all(c["status"] == "ok" for c in checks), "camadas geográficas divergentes")
    # A página não precisa dos identificadores internos de auditoria nem da chave do ponto.
    cross = [
        {k: v for k, v in r.items() if k in ("point", "year", "C", "NC", "SE", "NA")}
        for r in geo.pop("crosswalk")
    ]
    ids = {p.pop("key"): p["id"] for p in geo["points"]}
    geo["crosswalk"] = [dict(r, point=ids[r["point"]]) for r in cross]
    geo["rings"] = [dict(r, point=ids[r["point"]]) for r in geo["rings"]]

    data = {
        "doc": documentary(edition),
        "corpus": corpus(edition),
        "geo": geo,
        "geo_checks": checks,
        "br": municipal.build(dest, edition, source),
        "sat": satellite.load(dest),
        "farms": farms.build(dest, edition, source),
    }
    # Nomes de titulares ficam fora da página; seguem em locais.csv para consulta local.
    sites = [
        dict(id=s["id"], municipio=s["mun"], uf=s["uf"], lon=s["lon"], lat=s["lat"], titulares=" | ".join(s.pop("holders")))
        for s in data["farms"]["sites"]
    ]
    # Trechos dos relatórios também ficam fora da página; seguem em confronto.csv para codificar à mão.
    review = [
        dict(
            r,
            sites=" | ".join(r["sites"]),
            properties=" | ".join(r["properties"]),
            passage=r["passage"],
            conclusao_do_auditor="",
            observacao="",
        )
        for r in data["farms"]["confront"]
    ]
    # A comparação com o CAR tem página própria e leve; o painel só aponta para ela.
    farm = data["farms"]
    audit_rows = farm["confront"]
    folder = edition / "corpus" / (edition / "corpus/LATEST").read_text(encoding="utf-8").strip()
    # Nomes de fazendas e grupos ficam só nos CSV, fora da página.
    raw = farm.pop("members")
    listed = [{COLUMNS.get(k, k): v for k, v in r.items() if k != "unit"} for r in raw]
    coverage = [{COLUMNS.get(k, k): v for k, v in r.items()} for r in farm.pop("coverage")]
    per_property = car.by_property(farm["confront"], farm["parcels"], farm["sites"])
    confront = car.page_data(farm.pop("confront"), farm.pop("parcels"), farm["sites"])
    confront["members"] = farm.pop("branches")
    analysis = branches.analyse(raw, confront["parcels"])
    farm.pop("rules")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    template = TEMPLATE.read_text(encoding="utf-8")
    require(template.count("__DATA__") == 1, "molde do painel")
    html = template.replace("__DATA__", payload)

    base = edition / "panel"
    base.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=base) as temp:
        temp = Path(temp)
        (temp / "Observatorio.html").write_text(html, encoding="utf-8")
        (temp / "data.json").write_text(payload, encoding="utf-8")
        write_csv(temp / "geo_checks.csv", geo_checks)
        if sites:
            write_csv(temp / "locais.csv", sites)
        if review:
            write_csv(temp / "confronto.csv", review)
        if listed:
            write_csv(temp / "filiais.csv", listed)
        if analysis["items"]:
            write_csv(temp / "filiais_imoveis.csv", branches.table(analysis))
            (temp / "Analise_filiais.html").write_text(branches.page(analysis), encoding="utf-8")
        water.report(
            dest / "territory_sources/national", raw, farm["sites"], farms.distance, farms.JOIN_KM, temp
        )
        if coverage:
            write_csv(temp / "filiais_cobertura.csv", coverage)
        study.report(
            temp,
            json.loads((folder / "summary.json").read_text(encoding="utf-8")),
            declarations.read(folder, declarations.pages(source)),
            audit_rows,
            raw,
            confront["parcels"],
            dest / "validacao",
        )
        if per_property:
            write_csv(temp / "confronto_imoveis.csv", per_property)
        light = json.dumps(confront, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        (temp / "Confronto.html").write_text(
            CONFRONT.read_text(encoding="utf-8").replace("__DATA__", light), encoding="utf-8"
        )
        manifest = {
            "documentary": data["doc"]["edition"],
            "territory": geo["territory_edition"],
            "files": {p.name: digest(p) for p in sorted(temp.iterdir())},
        }
        (temp / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        stamp = digest(temp / "manifest.json")[:16]
        out = base / stamp
        out.mkdir(exist_ok=True)
        for p in temp.iterdir():
            p.replace(out / p.name)
    (base / "LATEST").write_text(stamp, encoding="utf-8")
    return out
