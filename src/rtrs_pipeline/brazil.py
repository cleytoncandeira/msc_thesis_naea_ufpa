"""Municipal soybean and fire context. All queries are country-wide."""

import csv
import io
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyogrio
import requests
import shapely as sh

from .agents import latest
from .storage import write
from .synthesis import digest, require

YEARS = range(2017, 2025)
VARS = {
    "214": "tonnes",
    "216": "harvest_ha",
    "8331": "planted_ha",
    "215": "value_k_brl",
}


def geography(cache):
    m, _, w, fields = pyogrio.raw.read(
        cache / "mun2024.zip",
        columns=["CD_MUN", "NM_MUN", "SIGLA_UF", "NM_REGIA", "AREA_KM2"],
    )
    cols = dict(zip(m["fields"], fields, strict=True))
    cities = {}
    geoms = []
    for i, g in enumerate(sh.from_wkb(w)):
        k = cols["CD_MUN"][i]
        if k in ("4300001", "4300002"):
            continue
        cities[k] = dict(
            ibge=k,
            name=cols["NM_MUN"][i],
            uf=cols["SIGLA_UF"][i],
            region=cols["NM_REGIA"][i],
            km2=float(cols["AREA_KM2"][i]),
        )
        geoms.append(g)
    require(
        len(cities) == len(geoms) and len({x["uf"] for x in cities.values()}) == 27,
        "malha municipal inválida",
    )
    return cities, np.array(geoms)


def fire_points(cache, cities, geoms):
    sh.prepare(geoms)
    ids = np.array(list(cities))
    records = {}
    for y in YEARS:
        with zipfile.ZipFile(cache / f"{y}.zip") as z:
            (name,) = [k for k in z.namelist() if k.endswith(".csv")]
            with z.open(name) as f:
                reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig"))
                require(
                    next(reader)[1:5] == ["foco_id", "lat", "lon", "data_pas"],
                    "layout INPE",
                )
                coords = [(float(r[3]), float(r[2])) for r in reader if r]
        tree = sh.STRtree(sh.points(coords))
        a, b = tree.query(geoms, predicate="contains")
        unique = np.bincount(b, minlength=len(coords))[b] == 1
        counts = Counter(ids[a[unique]].tolist())
        records[str(y)] = {
            "total": len(coords),
            "excluded": len(coords) - sum(counts.values()),
            "counts": counts,
        }
        print(y, len(coords), records[str(y)]["excluded"], flush=True)
    return records


def clearings(cache, cities, geoms):
    import shutil

    sh.prepare(geoms)
    ids = np.array(list(cities))
    stats = {str(y): dict(total=0, excluded=0, counts=Counter()) for y in YEARS}
    for bi in (
        "pantanal",
        "pampa",
        "amazonia",
        "mata_atlantica",
        "cerrado",
        "caatinga",
    ):
        (file,) = cache.glob(f"yearly_deforestation_biome_{bi}_v*.zip")
        with TemporaryDirectory(dir=cache) as tmp:
            with zipfile.ZipFile(file) as z:
                for name in z.namelist():
                    if Path(name).suffix.lower() in (
                        ".shp",
                        ".dbf",
                        ".shx",
                        ".prj",
                        ".cpg",
                    ):
                        with (
                            z.open(name) as src,
                            (Path(tmp) / Path(name).name).open("wb") as dst,
                        ):
                            shutil.copyfileobj(src, dst)
            (shp,) = Path(tmp).glob("*.shp")
            info = pyogrio.read_info(shp)
            require(info["crs"] == "EPSG:4674", "CRS PRODES")
            for start in range(0, info["features"], 50000):
                m, _, w, fields = pyogrio.raw.read(
                    shp,
                    columns=["year", "main_class"],
                    skip_features=start,
                    max_features=50000,
                )
                cols = dict(zip(m["fields"], fields, strict=True))
                take = np.isin(cols["year"], list(YEARS)) & (
                    cols["main_class"] == "DESMATAMENTO"
                )
                if not take.any():
                    continue
                years = cols["year"][take].astype(int)
                pts = sh.point_on_surface(sh.from_wkb(w[take]))
                a, b = sh.STRtree(pts).query(geoms, predicate="contains")
                unique = np.bincount(b, minlength=len(pts))[b] == 1
                for y in YEARS:
                    rec = stats[str(y)]
                    rec["total"] += int((years == y).sum())
                    rec["counts"].update(ids[a[unique & (years[b] == y)]].tolist())
        print(bi, sum(v["total"] for v in stats.values()), flush=True)
    for v in stats.values():
        v["excluded"] = v["total"] - sum(v["counts"].values())
    return stats


def pam_url(y, n):
    return f"https://apisidra.ibge.gov.br/values/t/5457/n{n}/all/v/214,216,8331,215/p/{y}/c782/40124"


def pam(cache, y, cities):
    data = defaultdict(dict)
    for n in (1, 6):
        path = cache / f"pam{y}_{n}.json"
        if not path.exists():
            response = requests.get(pam_url(y, n), timeout=(15, 100))
            response.raise_for_status()
            require(
                isinstance(response.json(), list) and len(response.json()) >= 5,
                "PAM incompleta",
            )
            with TemporaryDirectory(dir=cache) as temp:
                p = Path(temp) / path.name
                p.write_bytes(response.content)
                p.replace(path)
        for row in json.loads(path.read_bytes())[1:]:
            k = row["D1C"] if n == 6 else "BR"
            field = VARS[row["D2C"]]
            require(
                row["D4C"] == "40124"
                and row["D3C"] == str(y)
                and row["NC"] == str(n)
                and (n == 1 or k in cities)
                and field not in data[k],
                "PAM incompatível",
            )
            v = row["V"]
            require(v in ("-", "...", "..", "X") or v.isdigit(), "valor desconhecido")
            data[k][field] = int(v) if v.isdigit() else 0 if v == "-" else None
            if field == "tonnes":
                data[k]["symbol"] = v if not v.isdigit() else ""
    country = data.pop("BR")
    require(all(len(r) == 5 for r in data.values()), "faltam variáveis")
    for f in ("tonnes", "harvest_ha", "planted_ha"):
        require(
            sum(z[f] or 0 for z in data.values()) == country[f],
            f"total nacional divergente {y} {f}",
        )
    return data, country


def flags(d):
    pts = {p["point"]: p["ibge"] for p in d["points"]}
    static = Counter(pts.values())
    strict = {p["ibge"] for p in d["points"] if p["explicit"] and not p["uf_conflict"]}
    annual = defaultdict(set)
    for r in d["observations"]:
        if r["point"] and str(r["year"]).isdigit():
            annual[int(r["year"])].add(pts[r["point"]])
    return static, strict, annual


def aggregate(rows):
    soy = [x for x in rows if (x["tonnes"] or 0) > 0]
    total = sum(r["tonnes"] for r in soy)
    result = dict(
        units=len(rows),
        producers=len(soy),
        tonnes=total,
        harvest_ha=sum(r["harvest_ha"] or 0 for r in rows),
        fires=sum(r["fires"] for r in rows),
        polygons=sum(r["polygons"] for r in rows),
    )
    for label in ("points", "strict", "same_year"):
        sub = [x for x in soy if x[label]]
        t = sum(x["tonnes"] for x in sub)
        result[label + "_n"] = len(sub)
        result[label + "_t"] = t
        result[label + "_pct"] = round(100 * t / total, 4) if total else None
    return result


def publish(folder, cache, cities, fire, loss):
    d = json.loads((folder / "br.json").read_bytes())
    static, strict, annual = flags(d)
    require(set(static) <= set(cities), "ponto fora da malha")
    rows = []
    summary = []
    balance = []
    for y in YEARS:
        data, national = pam(cache, y, cities)
        f, l = fire[str(y)], loss[str(y)]
        yr = []
        for k, city in cities.items():
            base = data.get(k, {})
            yr.append(
                dict(
                    **city,
                    year=y,
                    points=static[k],
                    strict=int(k in strict),
                    same_year=int(k in annual[y]),
                    tonnes=base.get("tonnes"),
                    symbol=base.get("symbol", "ausente"),
                    harvest_ha=base.get("harvest_ha"),
                    planted_ha=base.get("planted_ha"),
                    value_k_brl=base.get("value_k_brl"),
                    fires=f["counts"].get(k, 0),
                    polygons=l["counts"].get(k, 0),
                )
            )
        rows.extend(yr)
        for uf in ["BR"] + sorted({x["uf"] for x in yr}):
            summary.append(
                dict(
                    year=y,
                    uf=uf,
                    **aggregate(yr if uf == "BR" else [x for x in yr if x["uf"] == uf]),
                )
            )
        require(
            all(
                sum(x["counts"].values()) + x["excluded"] == x["total"] for x in (f, l)
            ),
            "contagem espacial inconsistente",
        )
        balance.append(
            dict(
                year=y,
                source_rows=len(data),
                unlisted=len(cities) - len(data),
                null_t=sum(x["tonnes"] is None for x in yr),
                fires=f["total"],
                fires_out=f["excluded"],
                polygons=l["total"],
                polygons_out=l["excluded"],
                value_diff_k_brl=sum(x["value_k_brl"] or 0 for x in yr)
                - national["value_k_brl"],
            )
        )
    dest = folder / "brazil"
    dest.mkdir(exist_ok=True)
    files = (
        [cache / "mun2024.zip"]
        + [cache / f"{y}.zip" for y in YEARS]
        + [cache / f"pam{y}_{n}.json" for y in YEARS for n in (1, 6)]
        + sorted(cache.glob("yearly_deforestation_biome_*_v*.zip"))
    )
    inputs = {p.name: digest(p) for p in files}
    meta = json.loads((folder / "manifest.json").read_bytes())
    require(
        all(
            inputs[k] == meta["inputs"][k]
            for k in ["mun2024.zip"] + [f"{y}.zip" for y in YEARS]
        ),
        "fontes geográficas divergentes",
    )
    with TemporaryDirectory(dir=dest) as tmp:
        stage = Path(tmp)
        for name, a in [
            ("municipios", rows),
            ("resumo", summary),
            ("controle", balance),
        ]:
            write(stage / (name + ".csv"), a, list(a[0]))
        panel = dict(
            columns=list(rows[0]),
            rows=[list(x.values()) for x in rows],
            summary=summary,
        )
        (stage / "panel.json").write_text(
            json.dumps(panel, ensure_ascii=False, separators=(",", ":")),
            encoding="utf8",
        )
        m = dict(
            source=digest(folder / "br.json"),
            code=digest(Path(__file__)),
            inputs=inputs,
            files={p.name: digest(p) for p in stage.iterdir()},
        )
        mf = stage / "manifest.json"
        mf.write_text(json.dumps(m, sort_keys=True, indent=2))
        stamp = digest(mf)[:16]
        out = dest / stamp
        if not out.exists():
            stage.rename(out)
        require(
            digest(out / "manifest.json")[:16] == stamp
            and all(digest(out / k) == v for k, v in m["files"].items()),
            "edição alterada",
        )
        (dest / "LATEST.tmp").write_text(stamp)
        (dest / "LATEST.tmp").replace(dest / "LATEST")
    return out


def build(root):
    folder, m = latest(root / "national")
    require(m["files"]["br.json"] == digest(folder / "br.json"), "inventário alterado")
    cache = root.parent / "territory_sources"
    cities, g = geography(cache)
    return publish(
        folder,
        cache,
        cities,
        fire_points(cache, cities, g),
        clearings(cache, cities, g),
    )
