"""Local spatial overlays. No point, polygon or report is sent to a web service."""

import csv
import io
import json
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyogrio
import shapely as sh
from shapely.ops import transform

from .national import in_parcels
from .storage import write
from .synthesis import digest, require
from .territory import GEOD, PROJECT


def batch_files(file):
    with file.open("rb") as f:
        f.seek(max(0, file.stat().st_size - 1400))
        matched = int(re.search(rb'"numberMatched":\s*(\d+)', f.read())[1])
    pages = (
        [file]
        if matched <= 10000
        else [file.with_suffix(".sorted" + str(j)) for j in range(0, matched, 10000)]
    )
    return matched, pages


def car_scan(cache, points):
    idx = sh.STRtree([sh.Point(p["lon"], p["lat"]) for p in points])
    polygons = {}
    hits = []
    checks = []
    for file in sorted((cache / "brcar").glob("*.json")):
        count, pages = batch_files(file)
        codes = set()
        ids = set()
        for page in pages:
            layer = json.loads(page.read_bytes())
            require(
                layer["numberMatched"] == count
                and layer["numberReturned"] == len(layer["features"]),
                "CAR incompleto",
            )
            require(
                "4674" in layer["crs"]["properties"]["name"]
                or "4326" in layer["crs"]["properties"]["name"],
                "CRS CAR",
            )
            for x in layer["features"]:
                ids.add(x["id"])
                v = x["properties"]
                codes.add(str(v["cod_municipio_ibge"]))
                if v["status_imovel"] != "AT" or not x["geometry"]:
                    continue
                g = sh.geometry.shape(x["geometry"])
                for j in idx.query(g):
                    pt = points[j]
                    if pt["ibge"] != str(v["cod_municipio_ibge"]):
                        continue
                    poly = sh.make_valid(g)
                    if not poly.contains(idx.geometries[j]):
                        continue
                    key = v["cod_imovel"]
                    require(
                        key not in polygons or polygons[key].equals(poly),
                        "CAR com versões conflitantes",
                    )
                    polygons[key] = poly
                    hits.append(
                        dict(
                            point=pt["point"],
                            car=key,
                            source=x["id"],
                            ha=v["area"],
                            created=v["dat_criacao"],
                            kind=v["tipo_imovel"],
                        )
                    )
            del layer
        require(len(ids) == count, "CAR com repetição na paginação")
        checks.append(
            dict(
                batch=file.stem,
                expected=count,
                unique=len(ids),
                municipalities="|".join(sorted(codes)),
                files="|".join(x.name for x in pages),
            )
        )
    require(len({(h["point"], h["car"]) for h in hits}) == len(hits), "CAR repetido")
    seen = {k for c in checks for k in c["municipalities"].split("|")}
    require({p["ibge"] for p in points} <= seen, "faltam municípios no CAR")
    return polygons, hits, checks


def circle(x, y):
    angles = np.arange(0, 360, 2)
    a, b, _ = GEOD.fwd(np.full(180, x), np.full(180, y), angles, np.full(180, 1000.0))
    return sh.Polygon(np.column_stack([a, b]))


def project(g):
    return sh.make_valid(transform(PROJECT, g))


def overlay(cache, targets):
    keys = list(targets)
    tree = sh.STRtree(list(targets.values()))
    years = range(2017, 2026)
    impacts = defaultdict(list)
    meta = []
    for bi in (
        "pantanal",
        "pampa",
        "amazonia",
        "mata_atlantica",
        "cerrado",
        "caatinga",
    ):
        (file,) = cache.glob(f"yearly_deforestation_biome_{bi}_v*.zip")
        print("PRODES", bi, flush=True)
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
            require(info["crs"] == "EPSG:4674", "PRODES CRS")
            totals = Counter()
            for start in range(0, info["features"], 50000):
                args = dict(skip_features=start, max_features=50000)
                ids, bounds = pyogrio.read_bounds(shp, **args)
                m, _, _, fields = pyogrio.raw.read(
                    shp, read_geometry=False, columns=["year", "main_class"], **args
                )
                attr = dict(zip(m["fields"], fields, strict=True))
                year = attr["year"]
                require(len(year) == len(ids), "PRODES divergente")
                valid = (
                    (year >= 2017)
                    & (year <= 2025)
                    & (attr["main_class"] == "DESMATAMENTO")
                )
                totals.update(map(int, year[valid]))
                if not valid.any():
                    continue
                cand = np.unique(tree.query(sh.box(*bounds[:, valid]))[0])
                if not len(cand):
                    continue
                subset = ids[valid][cand]
                m, idx, wkb, fields = pyogrio.raw.read(
                    shp, fids=subset, columns=["year", "fid"], return_fids=True
                )
                require(np.array_equal(idx, subset), "ordem PRODES")
                cols = dict(zip(m["fields"], fields, strict=True))
                geoms = sh.from_wkb(wkb)
                for i, j in tree.query(geoms).T:
                    g = sh.make_valid(geoms[i]).intersection(tree.geometries[j])
                    if g.area > 0:
                        impacts[keys[j], int(cols["year"][i])].append(
                            (bi, str(cols["fid"][i]), g)
                        )
            print(bi, totals, flush=True)
            for y in years:
                meta.append(dict(biome=bi, year=y, count=totals[y], source=file.name))
    return impacts, meta


def fire(cache, parcels):
    out = {}
    for year in range(2017, 2026):
        with zipfile.ZipFile(cache / f"{year}.zip") as z:
            (name,) = [k for k in z.namelist() if k.endswith(".csv")]
            with z.open(name) as f:
                reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig"))
                require(
                    next(reader)[1:5] == ["foco_id", "lat", "lon", "data_pas"], "focos"
                )
                xx = []
                yy = []
                for r in reader:
                    if r:
                        xx.append(float(r[3]))
                        yy.append(float(r[2]))
        for r in in_parcels(parcels, xx, yy, year):
            out[r["parcel"], year] = r["inside"]
    return out


def compute(cache, d, folder):
    cars, hits, checks = car_scan(cache, d["points"])
    print("CAR", len(cars), len(hits), flush=True)
    sigef = sigef_shapes(folder)
    disks = {r["point"]: circle(r["lon"], r["lat"]) for r in d["points"]}
    targets = {**disks, **cars, **sigef}
    groups = {
        k: "CAR" if k in cars else "SIGEF" if k in sigef else "1 km" for k in targets
    }
    impacts, meta = overlay(cache, targets)
    fires = fire(cache, cars)
    for r in d["parcel_fires"]:
        fires[r["parcel"], r["year"]] = r["inside"]
    for r in d["annual"]:
        fires[r["point"], r["year"]] = r["fire1"]
    results = []
    for key, g in targets.items():
        projected = project(g)
        interior = projected.buffer(-30)
        for y in range(2017, 2026):
            parts = impacts.get((key, y), [])
            loss = project(sh.union_all([x[2] for x in parts])) if parts else None
            area = loss.area / 10000 if parts else 0
            results.append(
                dict(
                    id=key,
                    layer=groups[key],
                    year=y,
                    ha=round(projected.area / 10000, 5),
                    loss_ha=round(area, 5),
                    interior_ha=round(loss.intersection(interior).area / 10000, 5)
                    if parts
                    else 0,
                    fires=fires[key, y],
                    features="|".join(sorted({b + "_" + i for b, i, _ in parts})),
                )
            )
    return results, meta, hits, checks, cars


def water(cache, targets):
    import rasterio as rio
    from rasterio.features import geometry_mask, geometry_window

    keys = list(targets)
    idx = sh.STRtree(list(targets.values()))
    totals = defaultdict(lambda: np.zeros(5))
    tiles = []
    for file in sorted(cache.glob("seasonality_*_v1_5_2024.tif")):
        with rio.open(file) as ds:
            require(ds.crs.to_epsg() == 4326 and ds.count == 1, "grade JRC")
            extent = sh.box(*ds.bounds)
            tiles.append(extent)
            for j in idx.query(extent, predicate="intersects"):
                k = keys[j]
                g = targets[k]
                w = geometry_window(ds, [g])
                tr = ds.window_transform(w)
                a = ds.read(1, window=w)
                mask = geometry_mask([g], a.shape, tr, invert=True)
                require(not np.any(mask & (a > 12) & (a != 255)), "classe JRC")
                lat = tr.f + tr.e * np.arange(a.shape[0])
                weights = np.array(
                    [
                        abs(
                            GEOD.polygon_area_perimeter(
                                [0, tr.a, tr.a, 0], [y, y, y + tr.e, y + tr.e]
                            )[0]
                        )
                        / 10000
                        for y in lat
                    ]
                )
                totals[k] += np.array(
                    [
                        float(np.dot(weights, x.sum(axis=1)))
                        for x in (
                            mask,
                            mask & (a == 255),
                            mask & (a > 0) & (a < 12),
                            mask & (a == 12),
                            mask & (a == 0),
                        )
                    ]
                )
    coverage = sh.union_all(tiles).buffer(1e-9)
    out = []
    for k, g in targets.items():
        require(coverage.covers(g), "falta mosaico JRC")
        total, nodata, season, full, zero = totals[k]
        require(
            abs(total - (nodata + season + full + zero)) < 0.0001,
            "classes incompatíveis",
        )
        out.append(
            dict(
                id=k,
                grid_ha=round(float(total), 4),
                masked_ha=round(float(nodata), 4),
                seasonal_ha=round(float(season), 4) if total > nodata else None,
                permanent_ha=round(float(full), 4) if total > nodata else None,
            )
        )
    return out


def validate(series, waters, ids):
    require(
        len(series) == 9 * len(ids)
        and {(x["id"], x["year"]) for x in series}
        == {(i, y) for i in ids for y in range(2017, 2026)},
        "grade anual incompleta ou duplicada",
    )
    require(
        len(waters) == len(ids) and {x["id"] for x in waters} == ids, "água incompleta"
    )
    require(
        all(
            0 <= x["interior_ha"] <= x["loss_ha"] <= x["ha"] + 0.01 and x["fires"] >= 0
            for x in series
        ),
        "medida inválida",
    )


def sigef_shapes(folder):
    return {
        x["properties"]["parcel"]: sh.geometry.shape(x["geometry"])
        for x in json.loads((folder / "parcel_candidates.geojson").read_bytes())[
            "features"
        ]
    }


def publish(folder, cache, d, a, waters):
    from .storage import read

    series, meta, hits, batches, cars = a
    sig = sigef_shapes(folder)
    validate(series, waters, {p["point"] for p in d["points"]} | set(cars) | set(sig))
    residual = folder.parent / "residual.csv"
    missing = {r["document"]: r for r in d["documents"] if not r["points"]}
    rows = (
        read(residual)
        if residual.exists()
        else [
            dict(document=k, pdf=v["pdf"], page="", status="pendente", anchor="")
            for k, v in missing.items()
        ]
    )
    require(
        len(rows) == len(missing)
        and {r["document"] for r in rows} == set(missing)
        and all(r["pdf"] == missing[r["document"]]["pdf"] for r in rows),
        "revisão residual incompatível",
    )
    mentions = {
        (r["pdf"], r["value"])
        for r in read(folder / "identifiers.csv")
        if r["kind"] == "CAR" and r["valid_prefix"] == "True"
    }
    docs = defaultdict(set)
    for r in d["observations"]:
        docs[r["point"]].add(r["pdf"])
    pairs = []
    for h in hits:
        k = h["point"]
        h["same_pdf"] = "|".join(
            sorted(pdf for pdf in docs[k] if (pdf, h["car"]) in mentions)
        )
        for s in d["sigef"]:
            if s["point"] == k and s["prior"]:
                g, t = project(cars[h["car"]]), project(sig[s["parcel"]])
                pairs.append(
                    dict(
                        point=k,
                        car=h["car"],
                        parcel=s["parcel"],
                        iou=round(g.intersection(t).area / g.union(t).area, 6),
                    )
                )
    inputs = (
        {cache / m["source"] for m in meta}
        | set(cache.glob("seasonality_*_v1_5_2024.tif"))
        | {
            cache / "brcar" / name
            for b in batches
            for name in b["files"].split("|") + [b["batch"] + ".json"]
        }
        | {cache / f"{y}.zip" for y in range(2017, 2026)}
    )
    hashes = {p.relative_to(cache).as_posix(): digest(p) for p in sorted(inputs)}
    national = json.loads((folder / "manifest.json").read_bytes())
    require(
        all(
            national["inputs"][f"{y}.zip"] == hashes[f"{y}.zip"]
            for y in range(2017, 2026)
        ),
        "versões de focos divergentes",
    )
    dest = folder / "landscape"
    dest.mkdir(exist_ok=True)
    tables = dict(
        annual=series,
        prodes=meta,
        car_points=hits,
        batches=batches,
        water=waters,
        residual=rows,
        agreement=pairs,
    )
    with TemporaryDirectory(dir=dest) as temp:
        work = Path(temp)
        for name, records in tables.items():
            if records:
                write(work / (name + ".csv"), records, list(records[0]))
        (work / "car.geojson").write_text(
            json.dumps(
                dict(
                    type="FeatureCollection",
                    features=[
                        dict(
                            type="Feature",
                            properties=dict(car=k),
                            geometry=sh.geometry.mapping(g),
                        )
                        for k, g in cars.items()
                    ],
                )
            ),
            encoding="utf8",
        )
        (work / "panel.json").write_text(
            json.dumps(
                {k: v for k, v in tables.items() if k not in ("prodes", "batches")},
                allow_nan=False,
            ),
            encoding="utf8",
        )
        m = dict(
            source=digest(folder / "br.json"),
            code=digest(Path(__file__)),
            inputs=hashes,
            counts={k: len(v) for k, v in tables.items()},
            files={p.name: digest(p) for p in work.iterdir()},
        )
        manifest = work / "manifest.json"
        manifest.write_text(json.dumps(m, sort_keys=True, indent=2), encoding="utf8")
        key = digest(manifest)[:16]
        if not (dest / key).exists():
            work.rename(dest / key)
        require(
            digest(dest / key / "manifest.json")[:16] == key
            and all(digest(dest / key / k) == v for k, v in m["files"].items()),
            "edição ambiental corrompida",
        )
        (dest / "LATEST.tmp").write_text(key)
        (dest / "LATEST.tmp").replace(dest / "LATEST")
    return dest / key


def build(root):
    base = root / "national"
    key = (base / "LATEST").read_text().strip()
    require(re.fullmatch("[0-9a-f]{16}", key), "edição inválida")
    folder = base / key
    manifest = folder / "manifest.json"
    require(digest(manifest)[:16] == key, "manifesto inválido")
    require(
        all(
            digest(folder / k) == v
            for k, v in json.loads(manifest.read_bytes())["files"].items()
        ),
        "base nacional alterada",
    )
    cache = root.parent / "territory_sources"
    d = json.loads((folder / "br.json").read_bytes())
    a = compute(cache, d, folder)
    targets = {p["point"]: circle(p["lon"], p["lat"]) for p in d["points"]}
    return publish(
        folder, cache, d, a, water(cache, {**targets, **a[-1], **sigef_shapes(folder)})
    )
