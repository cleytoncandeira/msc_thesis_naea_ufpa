"""Geographic context. A candidate point never identifies the bounds of a farm."""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import fitz
import numpy as np
import shapely as sh
from pyproj import Geod, Transformer
from shapely.geometry import shape
from shapely.ops import transform

from . import territory_sources as src
from .page_verify import locate
from .storage import read, write
from .synthesis import digest, require

RADII = (1, 5, 10, 25, 50)
GEOD = Geod(ellps="GRS80")
PROJECT = Transformer.from_crs(
    4674, "+proj=laea +lat_0=-13 +lon_0=-56 +ellps=GRS80 +units=m", always_xy=True
).transform
ANG = r"""(\d{1,3})\s*[°º]\s*(\d{1,2})\s*['’′]\s*(\d{1,2}(?:[.,]\s*\d(?:\s?\d){0,4})?)\s*["”″'’]{1,2}\s*([SWO])"""
SEP = r"\s*(?:[/,;]|e|longitude:?|latitude:?)?\s*"
DMS = re.compile(r"(?<!\d)" + ANG + SEP + ANG, re.IGNORECASE)
DEC = re.compile(
    r"(?<!\d)(-\d{1,2}[.,]\d{4,8})" + SEP + r"(-\d{1,2}[.,]\d{4,8})(?!\d)",
    re.IGNORECASE,
)


def angle(parts):
    d, m, s, _h = parts
    s = float(s.replace(",", ".").replace(" ", ""))
    if int(m) >= 60 or s >= 60:
        return None
    return -(int(d) + int(m) / 60 + s / 3600)


def parse(text):
    text = " ".join(text.split())
    for pat in (DMS, DEC):
        for m in pat.finditer(text):
            a = m.groups()
            if pat is DMS:
                if (a[3].upper() == "S") == (a[7].upper() == "S"):
                    continue
                lat, lon = angle(a[:4]), angle(a[4:])
                if a[3].upper() != "S":
                    lat, lon = lon, lat
                if None in (lat, lon):
                    continue
            else:
                lon, lat = sorted(float(v.replace(",", ".")) for v in a)
            if src.BOX[0] < lon < src.BOX[2] and src.BOX[1] < lat < src.BOX[3]:
                yield (
                    round(lon, 6),
                    round(lat, 6),
                    m[0],
                    text[max(0, m.start() - 105) : m.start()],
                )


def extract(root, edition, originals, bounds):
    versions = {x["block_id"]: x for x in read(root / "full_review/versions.csv")}
    blocks = read(edition / "benchmarks.csv")
    ids = {b["block_id"].split("#")[0] for b in blocks}
    paths = locate(originals, ids)
    require(ids == paths.keys(), "PDF ausente ou alterado no piloto territorial")
    sources = []
    points = {}
    seen = set()
    for b in blocks:
        bid = b["block_id"]
        v = versions[bid]
        with fitz.open(paths[bid.split("#")[0]]) as doc:
            for n in range(int(v["start"]), int(v["end"]) + 1):
                for lon, lat, quote, context in parse(doc[n - 1].get_text()):
                    matches = [
                        code
                        for code, g in bounds.items()
                        if g.contains(sh.Point(lon, lat))
                    ]
                    if len(matches) != 1:
                        continue
                    code = matches[0]
                    key = f"{lon:.6f},{lat:.6f}"
                    if (bid, n, key) in seen:
                        continue
                    seen.add((bid, n, key))
                    points[key] = {"id": key, "lon": lon, "lat": lat, "code": code}
                    sources.append(
                        {
                            "point": key,
                            "code": code,
                            "unit": b["unit"],
                            "year": int(b["year"]),
                            "block": bid,
                            "pdf": v["pdf"],
                            "page": n,
                            "quote": quote,
                            "context": context,
                            "version": b["version"],
                        }
                    )
    require(bool(points), "sem pontos candidatos na área do piloto")
    return list(points.values()), sources


def ring_geometries(lon, lat):
    angles = np.arange(0, 360, 1, dtype=float)
    prev = sh.Polygon()
    for km in RADII:
        x, y, _ = GEOD.fwd(
            np.full(360, lon, dtype=float),
            np.full(360, lat, dtype=float),
            angles,
            np.full(360, km * 1000.0),
        )
        require(
            min(x) > src.BOX[0]
            and max(x) < src.BOX[2]
            and min(y) > src.BOX[1]
            and max(y) < src.BOX[3],
            "anel fora da janela",
        )
        circle = sh.Polygon(np.column_stack(PROJECT(x, y)))
        yield circle.difference(prev)
        prev = circle


def deforestation(cache):
    groups = defaultdict(list)
    for layer in src.LAYERS:
        doc = json.loads((cache / (layer.split(":")[0] + ".geojson")).read_bytes())
        src.check_layer(doc)
        require(
            {x["properties"]["year"] for x in doc["features"]}
            == set(range(2017, 2026)),
            "PRODES sem série completa",
        )
        for x in doc["features"]:
            t = x["properties"]
            require(
                t["main_class"].lower() == "desmatamento", "classe PRODES divergente"
            )
            g = sh.make_valid(transform(PROJECT, shape(x["geometry"])))
            if g.area:
                groups[t["year"]].append(g)
    return {y: sh.STRtree(gs) for y, gs in groups.items()}


def area(geom, tree):
    ids = tree.query(geom, predicate="intersects")
    if len(ids) == 0:
        return 0.0
    pieces = sh.intersection(tree.geometries[ids], geom)
    return round(sh.union_all(pieces).area / 10000, 4)


def distances(lon, lat, points):
    x, y = points.T
    _, _, meters = GEOD.inv(np.full_like(x, lon), np.full_like(y, lat), x, y)
    return np.bincount(
        np.searchsorted(np.array(RADII) * 1000, meters, side="left"), minlength=6
    )[:5].tolist()


def compute(cache, bounds, points):
    print("Cruzando PRODES, focos, cobertura e soja...", flush=True)
    production = src.pam(json.loads((cache / "soja.json").read_bytes()))
    cover = src.landcover(cache)
    prodes = deforestation(cache)
    fire = {}
    counts = {}
    for year, coords in src.fires(cache):
        a = np.asarray(coords, dtype=float)
        for code, g in bounds.items():
            fire[code, year] = int(sh.contains_xy(g, *a.T).sum())
        if year >= 2017:
            for p in points:
                counts[p["id"], year] = distances(p["lon"], p["lat"], a)
    annual = []
    for code, g in bounds.items():
        polygon = transform(PROJECT, g)
        for y in range(2000, 2026):
            r = cover[code, y]
            annual.append(
                dict(
                    code=code,
                    place=src.PLACES[code],
                    year=y,
                    **{
                        k: production.get((code, y), {}).get(k)
                        for k in ["planted_ha", "harvest_ha", "tonnes", "kg_ha"]
                    },
                    **{
                        k: round(r[k], 2)
                        for k in ["native_ha", "water_ha", "soy_map_ha", "mapped_ha"]
                    },
                    fires=fire.get((code, y)),
                    prodes_ha=area(polygon, prodes[y]) if y in prodes else None,
                )
            )
    rings = []
    for p in points:
        key = p["id"]
        for j, g in enumerate(ring_geometries(p["lon"], p["lat"])):
            for year in range(2017, 2026):
                rings.append(
                    {
                        "point": key,
                        "year": year,
                        "inner": RADII[j - 1] if j else 0,
                        "outer": RADII[j],
                        "ring_ha": round(g.area / 10000, 3),
                        "fires": counts[key, year][j],
                        "prodes_ha": area(g, prodes[year]),
                    }
                )
    return annual, rings


def run(root, edition, originals, cache):
    inputs = src.snapshot(cache)
    bounds = src.boundaries(cache)
    points, links = extract(root, edition, originals, bounds)
    print(
        f"{len(points)} pontos candidatos em {len({r['unit'] for r in links})} auditorias",
        flush=True,
    )
    annual, rings = compute(cache, bounds, points)
    data = {
        "annual": annual,
        "rings": rings,
        "points": points,
        "links": links,
        "places": src.PLACES,
        "boundaries": {
            c: list(g.simplify(0.002).exterior.coords) for c, g in bounds.items()
        },
    }
    return data, inputs


def join_audits(data, rows):
    matrix = defaultdict(dict)
    for x in rows:
        m = matrix[x["unit"], int(x["year"])]
        require(
            x["criterion"] not in m and x["status"] in ("C", "NC", "SE", "NA"),
            "matriz inválida",
        )
        m[x["criterion"]] = x["status"]
    annual = {(x["code"], x["year"]): x for x in data["annual"]}
    cross = {}
    for r in data["links"]:
        key = r["unit"], r["year"], r["point"]
        if key in cross:
            continue
        m = matrix[key[:2]]
        require(len(m) == 28, "auditoria ou ano divergente")
        counts = Counter(m.values())
        cross[key] = dict(
            unit=r["unit"],
            point=r["point"],
            **annual[r["code"], r["year"]],
            **{k: counts[k] for k in ("C", "NC", "SE", "NA")},
            **{"audit_" + k: m[k] for k in ("4.2", "4.4", "4.5", "5.1", "5.2")},
        )
    return list(cross.values())


def build(root, originals):
    base = root / "full_review/synthesis"
    stamp = (base / "LATEST").read_text().strip()
    require(re.fullmatch("[a-f0-9]{16}", stamp), "edição inválida")
    edition = base / stamp
    meta = json.loads((edition / "manifest.json").read_bytes())
    sources = {k.replace(chr(92), "/"): v for k, v in meta["inputs"].items()}
    require(
        digest(root / "full_review/versions.csv")
        == sources["full_review/versions.csv"],
        "versões divergentes",
    )
    for k in ("benchmarks.csv", "matrix.csv"):
        require(digest(edition / k) == meta["files"][k], "síntese alterada")
    data, inputs = run(root, edition, originals, root.parent / "territory_sources")
    data["crosswalk"] = join_audits(data, read(edition / "matrix.csv"))
    out = root / "territory"
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        d = Path(tmp)
        dest = d / "result"
        dest.mkdir()
        tables = ["annual", "rings", "points", "links", "crosswalk"]
        for k in tables:
            write(dest / (k + ".csv"), data[k], list(data[k][0]))
        (dest / "geo.json").write_text(
            json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf8"
        )
        manifest = {
            "edition": stamp,
            "synthesis": digest(edition / "manifest.json"),
            "inputs": inputs,
            "code": {p.name: digest(p) for p in [Path(__file__), Path(src.__file__)]},
            "counts": {k: len(data[k]) for k in tables},
            "files": {f.name: digest(f) for f in sorted(dest.iterdir())},
        }
        path = dest / "manifest.json"
        path.write_text(json.dumps(manifest, indent=2), encoding="utf8")
        key = digest(path)[:16]
        if not (out / key).exists():
            dest.rename(out / key)
        else:
            for f in dest.iterdir():
                require(
                    digest(f) == digest(out / key / f.name),
                    "edição territorial alterada",
                )
        (d / "LATEST").write_text(key)
        (d / "LATEST").replace(out / "LATEST")
    print(out / key)
