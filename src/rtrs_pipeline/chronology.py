"""Longitudinal panels on fixed footprints. Screening only."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio as rio
import shapely as sh
from rasterio.features import geometry_mask, geometry_window
from shapely.ops import transform

from . import chronology_io as io
from . import orbit
from . import parcel_history as ph
from . import territory as t
from . import territory_sources as src
from .storage import write
from .synthesis import digest, require


def rain(folder, geoms):
    weights = {}
    with rio.open(folder / "chirps-v3.0.2017.03.tif") as ds:
        require(ds.crs.to_epsg() == 4326, "projeção CHIRPS")
        grid = ds.transform
        win = geometry_window(ds, list(geoms.values()))
        for u, g in geoms.items():
            w = geometry_window(ds, [g])
            parts = []
            for i in range(w.row_off, w.row_off + w.height):
                for j in range(w.col_off, w.col_off + w.width):
                    cell = sh.box(*ds.xy(i, j, offset="ll"), *ds.xy(i, j, offset="ur"))
                    area = ph.project(g.intersection(cell)).area
                    if area > 0:
                        parts.append((i - win.row_off, j - win.col_off, area))
            weights[u] = parts
    result = {}
    for i in range(12 * 2016 + 11, 12 * 2026):
        with rio.open(folder / f"chirps-v3.0.{i // 12}.{i % 12 + 1:02d}.tif") as ds:
            require(ds.transform == grid and ds.crs.to_epsg() == 4326, "grade alterada")
            a = ds.read(1, window=win)
            for u, parts in weights.items():
                vals = [float(a[y, x]) for y, x, w in parts]
                require(
                    vals and all(0 <= q < 5000 for q in vals), "precipitação inválida"
                )
                result[u, i] = round(
                    float(np.average(vals, weights=[w for y, x, w in parts])), 2
                )
    return result


def masks(folder, geoms, catalog):
    targets = {}
    for u, (g, tile) in geoms.items():
        g = transform(orbit.UTM, g)
        k = next(k for k, r in catalog.items() if r["tile"] == tile)
        with rio.open(folder / (k + ".tif")) as ds:
            require(sh.box(*ds.bounds).contains(g), "cena truncada")
            w = geometry_window(ds, [g])
            mask = geometry_mask(
                [g], (w.height, w.width), ds.window_transform(w), invert=True
            )
            targets[u] = (tile, w, mask, ds.transform)
    return targets


def screen(folder, targets, catalog):
    scenes = []
    for k, r in catalog.items():
        with rio.open(folder / (k + ".tif")) as ds:
            for u, (tile, w, mask, grid) in targets.items():
                if tile != r["tile"]:
                    continue
                require(
                    ds.crs.to_epsg() == 32721 and ds.transform == grid, "grade inválida"
                )
                a = ds.read(1, window=w)
                valid = mask & np.isin(a, [4, 5, 6])
                pc = round(float(valid.sum() / mask.sum() * 100), 4)
                scenes.append(
                    {
                        "uid": u,
                        "date": r["date"],
                        "scene": k,
                        "valid_pct": pc,
                        "water_ha": round(int((mask & (a == 6)).sum()) * 0.04, 2),
                    }
                )
    return scenes


def aggregate(scenes, mm):
    grouped = {}
    for r in scenes:
        grouped.setdefault(
            (r["uid"], int(r["date"][:4]), int(r["date"][4:6])), []
        ).append(r)
    result = []
    for (u, y, m), rows in sorted(grouped.items()):
        require(
            len(rows) == 2 and len({x["date"] for x in rows}) == 2,
            "datas insuficientes",
        )
        obs = [x["water_ha"] for x in rows if x["valid_pct"] >= 95]
        result.append(
            {
                "uid": u,
                "year": y,
                "month": m,
                "accepted": len(obs),
                "water_ha": round(float(np.median(obs)), 3) if obs else None,
                "spread": round(max(obs) - min(obs), 3) if len(obs) == 2 else None,
                "rain_mm": mm[u, y * 12 + m - 1],
                "rain_prev": round(sum(mm[u, y * 12 + m - j] for j in [2, 3, 4]), 2),
            }
        )
    return result


def ecological(cache, gg, features):
    prodes = t.deforestation(cache)
    aq = orbit.scars(cache)
    result = []
    fires = {y: np.asarray(a).T for y, a in src.fires(cache, 2017)}
    layers = [
        x for x in features if x["properties"]["layer"] in ("CAR", "SIGEF", "atual")
    ]
    for x in layers:
        g = sh.geometry.shape(x["geometry"])
        a = ph.project(g)
        for y in range(2017, 2026):
            row = x["properties"]
            result.append(
                {
                    "uid": row["uid"],
                    "layer": row["layer"],
                    "year": y,
                    "ha": round(a.area / 10000, 4),
                    "fires": int(sh.contains_xy(g, *fires[y]).sum()),
                    "prodes_ha": t.area(a, prodes[y]),
                    "core30_ha": t.area(a.buffer(-30), prodes[y]),
                    "core100_ha": t.area(a.buffer(-100), prodes[y]),
                    "aq30_ha": (t.area(a, aq) or None) if y == 2024 else None,
                }
            )
    events = []
    for layer in src.LAYERS:
        for x in json.loads((cache / (layer.split(":")[0] + ".geojson")).read_bytes())[
            "features"
        ]:
            g = sh.make_valid(sh.geometry.shape(x["geometry"]))
            for uid, b in gg.items():
                if not g.intersects(b):
                    continue
                q = x["properties"]
                year = q["year"]
                geom = g.intersection(b)
                if geom.area:
                    events.append(
                        {
                            "type": "Feature",
                            "geometry": sh.geometry.mapping(geom),
                            "properties": {
                                "uid": uid,
                                "layer": "PRODES",
                                "year": year,
                                "image_date": q.get("image_date"),
                                "fid": q["fid"],
                                "biome": layer.split(":")[0],
                                "ha": round(ph.project(geom).area / 10000, 4),
                            },
                        }
                    )
    features.extend(events)
    return result


def edition(folder):
    stamp = (folder / "LATEST").read_text().strip()
    require(
        re.fullmatch("[a-f0-9]{16}", stamp)
        and digest(folder / stamp / "manifest.json")[:16] == stamp,
        "manifesto inválido",
    )
    return folder / stamp


def inputs(root, folder, sigef):
    geo = edition(root / "territory")
    orb = edition(geo / "orbit")
    cache = root.parent / "territory_sources"
    gmeta = json.loads((geo / "manifest.json").read_bytes())
    meta = json.loads((orb / "manifest.json").read_bytes())
    require(
        gmeta["edition"] == edition(root / "full_review/synthesis").name
        and gmeta["files"]["geo.json"] == digest(geo / "geo.json"),
        "base diferente",
    )
    require(
        meta["territory"] == geo.name
        and meta["files"]["perimeters.geojson"] == digest(orb / "perimeters.geojson"),
        "geometrias alteradas",
    )
    require(sigef.is_file(), "informe o parquet SIGEF com --sigef")
    links, inventory, features, gg = ph.reconcile(
        cache, json.loads((geo / "geo.json").read_bytes()), folder, sigef
    )
    polys = json.loads((orb / "perimeters.geojson").read_bytes())["features"]
    geoms = {
        x["properties"]["uid"]: (
            sh.geometry.shape(x["geometry"]),
            x["properties"]["tile"],
        )
        for x in polys
        if x["properties"]["tile"]
    }
    catalog = json.loads(io.CAT.read_bytes())
    for u, g in gg.items():
        for tile in ["XF", "XG", "WF", "XE"]:
            k = next(k for k, r in catalog.items() if r["tile"] == tile)
            with rio.open(cache / "time" / (k + ".tif")) as ds:
                if sh.box(*ds.bounds).contains(transform(orbit.UTM, g)):
                    geoms[u] = (g, tile)
                    break
    return orb, cache, links, inventory, features, gg, geoms, catalog


def contrast(folder, catalog, features, tmp):
    import base64
    import io as buf

    from PIL import Image, ImageDraw

    records = []
    photos = []
    cases = [f for f in features if f["properties"]["layer"] == "PRODES"]
    for event in cases:
        uid = event["properties"]["uid"]
        g = transform(orbit.UTM, sh.geometry.shape(event["geometry"]))
        base = next(
            f
            for f in features
            if f["properties"].get("uid") == uid and f["properties"]["layer"] == "CAR"
        )
        car = transform(orbit.UTM, sh.geometry.shape(base["geometry"]))
        # The 10 m chip comes from the public fixed tile window in chronology_io.
        frame = rio.Affine(10, 0, 630000, 0, -10, 8576020)
        if not sh.box(630000, 8563020, 668000, 8576020).contains(g.buffer(600)):
            continue
        cx, cy = (~frame) * (g.centroid.x, g.centroid.y)
        left, top = int(cx) // 2 * 2 - 60, int(cy) // 2 * 2 - 36
        aff = frame * rio.Affine.translation(left, top)

        def inside(poly, aff=aff):
            return geometry_mask([poly], (72, 120), aff, invert=True)

        target = inside(g)
        control = inside(g.buffer(200).difference(g.buffer(50)).intersection(car))
        for key, r in sorted(catalog.items(), key=lambda x: x[1]["date"]):
            if "bands" not in r:
                continue
            with rio.open(folder / (key + ".tif")) as ds:
                scl = (
                    ds.read(
                        1,
                        window=rio.windows.Window(
                            (left + 3000) // 2, (top + 2400) // 2, 60, 36
                        ),
                    )
                    .repeat(2, 0)
                    .repeat(2, 1)
                )
            with np.load(folder / (key + ".npz")) as f:
                red, nir, green = [
                    f[name][top : top + 72, left : left + 120].astype("float32") / 10000
                    + r["offset"]
                    for name in ["red", "nir", "green"]
                ]
            good = np.isin(scl, [4, 5, 6]) & (red > 0) & (nir > 0) & (green > 0)
            ndvi = orbit.index(nir, red)
            pc = min(float(good[target].mean()), float(good[control].mean()))
            a, b = [
                orbit.median(ndvi, good & mask, 9) if pc >= 0.9 else None
                for mask in [target, control]
            ]
            stamp = r["date"]
            records.append(
                {
                    "uid": uid,
                    "fid": event["properties"]["fid"],
                    "date": stamp,
                    "scene": key,
                    "valid_pct": round(100 * pc, 2),
                    "pixels": int((good & target).sum()),
                    "ndvi": a,
                    "ring": b,
                    "difference": round(a - b, 4)
                    if a is not None and b is not None
                    else None,
                }
            )
            with rio.open(
                tmp
                / (uid + "_" + str(event["properties"]["fid"]) + "_" + stamp + ".tif"),
                "w",
                driver="GTiff",
                compress="deflate",
                crs=32721,
                transform=aff,
                count=7,
                width=120,
                height=72,
                dtype="float32",
            ) as ds:
                for j, (name, v) in enumerate(
                    {
                        "nir": nir,
                        "red": red,
                        "green": green,
                        "scl": scl,
                        "valid": good,
                        "prodes": target,
                        "ring": control,
                    }.items(),
                    1,
                ):
                    ds.write(v.astype("float32"), j)
                    ds.set_band_description(j, name)
            rgb = np.clip(np.stack([nir, red, green], axis=-1) * 630, 0, 255).astype(
                "uint8"
            )
            rgb[~good] = [100, 100, 100]
            img = Image.fromarray(rgb).resize((480, 288), Image.Resampling.NEAREST)
            pen = ImageDraw.Draw(img)
            for part in sh.get_parts(g):
                if part.geom_type == "Polygon":
                    pen.line(
                        [
                            (4 * x, 4 * y)
                            for x, y in [
                                (~aff) * (x, y) for x, y in part.exterior.coords
                            ]
                        ],
                        fill="#fff38c",
                        width=2,
                    )
            bts = buf.BytesIO()
            img.save(bts, "PNG")
            photos.append(
                {
                    "uid": uid,
                    "date": stamp,
                    "png": base64.b64encode(bts.getvalue()).decode(),
                }
            )
    return records, photos


def build(root, folder, sigef):
    print("Verificando o catálogo e o cache de cenas públicas", flush=True)
    require(sigef.is_file(), "informe --sigef com o arquivo de parcelas")
    hashes = io.fetch(root.parent / "territory_sources")
    orb, cache, links, inventory, features, gg, geoms, catalog = inputs(
        root, folder, sigef
    )
    for k in json.loads((orb / "manifest.json").read_bytes())["inputs"]:
        if not k.endswith(".tif"):
            hashes[k] = digest(cache / k)
    print("Conferindo geometrias e séries ambientais", flush=True)
    hist = ecological(cache, gg, features)
    scenes = screen(cache / "time", masks(cache / "time", geoms, catalog), catalog)
    mm = rain(cache / "time", {u: g for u, (g, tile) in geoms.items()})
    monthly = aggregate(scenes, mm)
    out = orb / "chronology"
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as d:
        tmp = Path(d) / "result"
        tmp.mkdir()
        checks, photos = contrast(cache / "time", catalog, features, tmp)
        data = {
            "links": links,
            "inventory": inventory,
            "history": hist,
            "monthly": monthly,
            "checks": checks,
            "photos": photos,
            "events": [
                x["properties"]
                for x in features
                if x["properties"]["layer"] == "PRODES"
            ],
        }
        tables = {
            k: data[k] for k in ("links", "inventory", "history", "monthly", "checks")
        }
        tables["scenes"] = scenes
        tables["rain"] = [
            {"uid": u, "year": i // 12, "month": i % 12 + 1, "mm": v}
            for (u, i), v in mm.items()
        ]
        for k, rows in tables.items():
            if rows:
                write(tmp / (k + ".csv"), rows, list(rows[0]))
        for k, obj in [
            ("long.json", data),
            ("boundaries.geojson", {"type": "FeatureCollection", "features": features}),
            ("catalog.json", catalog),
        ]:
            (tmp / k).write_text(json.dumps(obj, allow_nan=False), encoding="utf8")
        meta = {
            "orbit": orb.name,
            "sigef": digest(sigef),
            "inputs": hashes,
            "code": {
                p.name: digest(p)
                for p in [Path(__file__), io.CAT, Path(ph.__file__), Path(io.__file__)]
            },
            "files": {p.name: digest(p) for p in sorted(tmp.iterdir())},
        }
        target = tmp / "manifest.json"
        target.write_text(json.dumps(meta, indent=2), encoding="utf8")
        stamp = digest(target)[:16]
        if not (out / stamp).exists():
            tmp.rename(out / stamp)
        else:
            require(
                all(digest(p) == digest(out / stamp / p.name) for p in tmp.iterdir()),
                "edição alterada",
            )
        (Path(d) / "LATEST").write_text(stamp)
        (Path(d) / "LATEST").replace(out / "LATEST")
    print(out / stamp)
