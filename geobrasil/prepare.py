"""Public inputs only. Process locally after fetching full national products."""

import io
import json
import os
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np
import rasterio
import shapely as sh
from pyproj import Transformer
from rtrs_pipeline.landscape import circle, overlay
from rtrs_pipeline.storage import read, write
from rtrs_pipeline.synthesis import digest, require
from shapely.ops import transform


def export(name, rows):
    rows = list(rows)
    write(dest / name, rows, rows[0].keys())


def tables():
    import python_calamine as pc
    import requests

    d = defaultdict(dict)
    for j, url in enumerate(
        Path(__file__).with_name("fontes.txt").read_text().splitlines()
    ):
        p = Path(f"mb{j}.xlsx")
        if not p.exists():
            r = requests.get(url, timeout=180)
            r.raise_for_status()
            p.write_bytes(r.content)
        if j >= 3:
            with zipfile.ZipFile(p) as z:
                (name,) = [
                    s for s in z.namelist() if s.endswith("-MUNICIPALITIES.xlsm")
                ]
                w = pc.CalamineWorkbook.from_filelike(io.BytesIO(z.read(name)))
        else:
            w = pc.CalamineWorkbook.from_path(str(p))
        rows = w.get_sheet_by_index(1).iter_rows()
        h = next(rows)
        require(
            h[9 if j == 0 else 5 if j < 3 else 2].endswith("GEOCODE"),
            "Verifique a grade, a cobertura e o formato das fontes geográficas",
        )
        years = {y: h.index("y" + str(y)) for y in range(2017, 2026)}
        for a in rows:
            code = str(int(a[9 if j == 0 else 5 if j < 3 else 2]))
            if j == 0:
                keys = ["irrigated"] + (["soy_irrigated"] if a[13] == "Soybean" else [])
            elif j == 1:
                keys = [{4: "primary_loss", 6: "secondary_loss"}[int(a[8])]]
            elif j == 2:
                keys = [{2: "primary", 3: "secondary", 5: "regrowth"}[int(a[8])]]
            elif j == 3:
                keys = ["burned"] + (["soy_burned"] if a[3] == 39 else [])
            else:
                keys = ["severity_area"] + (["high"] if 4 <= int(a[3]) <= 6 else [])
            for y, i in years.items():
                if a[i] == "":
                    continue
                v = float(a[i])
                require(
                    v >= 0,
                    "Verifique a grade, a cobertura e o formato das fontes geográficas",
                )
                b = d[code, y]
                for key in keys:
                    b[key] = b.get(key, 0) + v
                if j == 4:
                    b.setdefault("high", 0)
                if j == 3:
                    b.setdefault("soy_burned", 0)
                if j == 0:
                    b.setdefault("soy_irrigated", 0)
        print(j, len(d), flush=True)
    cols = sorted(set().union(*(set(v) for v in d.values())))
    export(
        "mapbiomas.csv",
        (
            dict(
                ibge=c, year=y, **{k: round(v[k], 5) if k in v else None for k in cols}
            )
            for (c, y), v in sorted(d.items())
        ),
    )


def climate():
    xy = np.array([(float(p["lon"]), float(p["lat"])) for p in points])
    values = []
    for year in range(1991, 2021):
        with rasterio.open(f"weather/chirps-v3.0.{year}.tif") as ds:
            require(
                ds.crs.to_epsg() == 4326,
                "Verifique a grade, a cobertura e o formato das fontes geográficas",
            )
            r, c = rasterio.transform.rowcol(ds.transform, *xy.T)
            values.append(ds.read(1)[r, c].astype(float))
    a = np.array(values)
    require(
        np.all((a >= 0) & (a < 9000)),
        "Verifique a grade, a cobertura e o formato das fontes geográficas",
    )
    export(
        "climate.csv",
        (
            dict(point=p["point"], mean=round(v.mean(), 4), sd=round(v.std(ddof=1), 4))
            for p, v in zip(points, a.T, strict=True)
        ),
    )


def init(root, out=None):
    global dest, points, targets

    def latest(p):
        return p / (p / "LATEST").read_text().strip()

    f = latest(root / "national")
    l = latest(f / "landscape")
    dest = out or root / "expansion"
    dest.mkdir(exist_ok=True)
    points = read(f / "points.csv")
    targets = {r["point"]: circle(float(r["lon"]), float(r["lat"])) for r in points}
    targets.update(
        {
            a["properties"]["car"]: sh.make_valid(sh.geometry.shape(a["geometry"]))
            for a in json.loads((l / "car.geojson").read_bytes())["features"]
        }
    )
    (dest / "source.txt").write_text(f.name + " " + l.name)


def spectral(inner=True):
    from rasterio.transform import from_origin

    base = Path("mod")
    days = [217] if inner == "third" else [193, 241] if inner else [161, 257]
    files = sorted(base.glob(f"*4{days[0]}.*_b01.tif"))
    require(
        len(files) == 22,
        "Verifique a grade, a cobertura e o formato das fontes geográficas",
    )
    with rasterio.open(files[0]) as ds:
        proj = Transformer.from_crs(4326, ds.crs, always_xy=True)
        scale = ds.transform.a
        origin = ds.transform
    tr = from_origin(
        origin.c - round(origin.c / scale) * scale,
        origin.f - round(origin.f / scale) * scale,
        scale,
        scale,
    )
    keys = list(targets)
    shapes = [sh.make_valid(transform(proj.transform, g)) for g in targets.values()]
    tree = sh.STRtree(shapes)

    def cells(g, inside):
        if g.is_empty:
            return []
        x, y, X, Y = g.bounds
        a, b = ~tr * (x, Y)
        c, d = ~tr * (X, y)
        r, c = np.mgrid[
            int(np.floor(b)) : int(np.ceil(d)), int(np.floor(a)) : int(np.ceil(c))
        ]
        x, y = tr * (c + 0.5, r + 0.5)
        ok = sh.contains_xy(g, x, y)
        if inside:
            h = scale / 2
            ok[ok] = sh.covers(g, sh.box(x[ok] - h, y[ok] - h, x[ok] + h, y[ok] + h))
        return list(zip(r[ok].tolist(), c[ok].tolist()))

    zones = {}
    for k, g in zip(keys, shapes):
        zones[k] = cells(g, not k.startswith("BR"))
        if k.startswith("BR"):
            center = targets[k].centroid
            from rtrs_pipeline.territory import GEOD

            def disk(m):
                a = np.arange(0, 360, 2)
                x, y, _ = GEOD.fwd(
                    np.full(180, center.x), np.full(180, center.y), a, np.full(180, m)
                )
                return transform(proj.transform, sh.Polygon(np.column_stack([x, y])))

            outer = disk(5000)
            ring = outer.difference(disk(2000))
            for i in tree.query(outer, predicate="intersects"):
                ring = ring.difference(shapes[i].buffer(scale * 0.71))
            zones["ring_" + k] = cells(ring, False)
    pixels = sorted(set().union(*zones.values()))
    idx = {v: i for i, v in enumerate(pixels)}
    x, y = tr * (
        np.array([c for r, c in pixels]) + 0.5,
        np.array([r for r, c in pixels]) + 0.5,
    )
    print("pixels", len(idx), flush=True)
    layers = []
    for day in days:
        a = np.full((8, len(idx)), np.nan)
        for f in sorted(base.glob(f"*2024{day}.*_b01.tif")):
            with rasterio.open(f) as ds:
                rr, cc = rasterio.transform.rowcol(ds.transform, x, y)
                sel = (rr >= 0) & (rr < ds.height) & (cc >= 0) & (cc < ds.width)
                if not sel.any():
                    continue
                tf = ds.transform
            for j, band in enumerate(
                ["b01", "b02", "b03", "b04", "b06", "b07", "state_500m", "qc_500m"]
            ):
                with rasterio.open(str(f).replace("b01.tif", band + ".tif")) as ds:
                    require(
                        tf == ds.transform,
                        "Verifique a grade, a cobertura e o formato das fontes geográficas",
                    )
                    a[j, sel] = (
                        ds.read(1, masked=True)[rr[sel], cc[sel]]
                        .astype(float)
                        .filled(np.nan)
                    )
        layers.append(a)
    raw = np.array(layers)
    np.savez_compressed(
        dest
        / ("third.npz" if inner == "third" else "inner.npz" if inner else "outer.npz"),
        raw=raw,
        coords=np.asarray(pixels),
        transform=np.asarray(tuple(tr)),
        zones=json.dumps({k: [idx[q] for q in a] for k, a in zones.items()}),
    )
    if inner == "third":
        summarize_pixels()


def summarize_pixels():
    with (
        np.load(dest / "outer.npz", allow_pickle=False) as data,
        np.load(dest / "inner.npz", allow_pickle=False) as extra,
        np.load(dest / "third.npz", allow_pickle=False) as third,
    ):
        zones = json.loads(str(data["zones"]))
        require(
            np.array_equal(data["coords"], extra["coords"])
            and str(data["zones"]) == str(extra["zones"]),
            "Verifique a grade, a cobertura e o formato das fontes geográficas",
        )
        require(
            np.array_equal(data["coords"], third["coords"])
            and str(data["zones"]) == str(third["zones"]),
            "Verifique a grade, a cobertura e o formato das fontes geográficas",
        )
        raw = np.concatenate((data["raw"], extra["raw"], third["raw"]))
    s, q = np.nan_to_num(raw[:, 6:8], nan=65535).astype(np.int64).transpose(1, 0, 2)
    good = (
        np.isfinite(raw).all(axis=1)
        & ((s & 0b1011011100000111) == 0)
        & (((s >> 6) & 3) != 3)
        & ((q & 3) <= 1)
    )
    for b in [1, 2, 3, 4, 6, 7]:
        good &= ((q >> (2 + 4 * (b - 1))) & 15) == 0
    b = raw[:, :6] / 10000
    good &= ((b >= 0) & (b <= 1)).all(axis=1)
    aug4 = ~good[1] & ~good[3] & good[4]
    b[3, :, aug4] = b[4, :, aug4]
    s[3, aug4] = s[4, aug4]
    good[3] |= aug4
    fallback = ~good[:2] & good[2:4]
    b = np.where(fallback[:, None, :], b[2:4], b[:2])
    s = np.where(fallback, s[2:4], s[:2])
    good = good[:2] | good[2:4]
    red, nir, blue, green, sw1, sw2 = b.transpose(1, 0, 2)

    def ratio(x, y):
        return np.divide(x, y, out=np.full_like(x, np.nan), where=y > 1e-6)

    def nd(a, b):
        return ratio(a - b, a + b)

    evi = ratio(2.5 * (nir - red), nir + 6 * red - 7.5 * blue + 1)
    evi[np.abs(evi) > 1] = np.nan
    indices = dict(
        ndvi=nd(nir, red),
        evi=evi,
        ndmi=nd(nir, sw1),
        ndwi=nd(green, nir),
        mndwi=nd(green, sw1),
        nbr=nd(nir, sw2),
        ndti=nd(red, green),
    )
    wet = (
        good
        & (indices["mndwi"] > 0)
        & (indices["ndwi"] > 0)
        & np.isin((s >> 3) & 7, [3, 5])
    )
    rows = []
    for k, ids in zones.items():
        common = good[:, ids].all(axis=0)
        water = wet[:, ids].all(axis=0)
        row = dict(
            id=k,
            pixels=len(ids),
            paired=int(common.sum()),
            wet=int(water.sum()),
            aug04=int((common & aug4[ids]).sum()),
            jul=int((common & fallback[0, ids]).sum()),
            aug=int((common & fallback[1, ids]).sum()),
        )
        for name, val in indices.items():
            a = val[:, ids]
            ok = np.isfinite(a).all(axis=0) & (water if name == "ndti" else common)
            valid = ok.sum() >= 3 and (name == "ndti" or ok.sum() * 2 >= len(ids))
            for j, t in enumerate(["early", "late"]):
                row[name + "_" + t] = (
                    round(float(np.median(a[j, ok])), 5) if valid else None
                )
            if name == "nbr":
                row["dnbr"] = (
                    round(float(np.median(a[0, ok] - a[1, ok])), 5) if valid else None
                )
        rows.append(row)
    export("spectral.csv", rows)


def provenance(inner=True):
    d = {
        k: v
        for key in (
            ["08-04"]
            if inner == "third"
            else ["07-11", "08-28"]
            if inner
            else ["06-09", "09-13"]
        )
        for k, v in json.loads(Path("mod/" + key + ".json").read_text()).items()
    }
    paths = {Path("mod") / k: u for k, u in d.items()}
    paths.update(
        {
            f: "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/annual/global/tifs/"
            + f.name
            for f in Path("weather").glob("*.tif")
        }
    )
    paths.update(
        {
            Path(f"mb{i}.xlsx"): u
            for i, u in enumerate(
                Path(__file__).with_name("fontes.txt").read_text().splitlines()
            )
        }
    )
    export(
        "third.csv" if inner == "third" else "second.csv" if inner else "first.csv",
        (dict(name=str(p), url=u, sha256=digest(p)) for p, u in sorted(paths.items())),
    )


def hydro(cache):
    # Distances are measured to centres of observed surface-water cells, including outside the target.
    from rasterio.features import geometry_window

    hits, _ = overlay(cache, targets)
    pieces = {k: sh.union_all([v[2] for v in vs]) for k, vs in hits.items()}
    keys = list(pieces)
    index = sh.STRtree(list(pieces.values()))
    minima = {k: float("inf") for k in pieces}
    missing = set()
    for tile in sorted(cache.glob("seasonality_*_v1_5_2024.tif")):
        with rasterio.open(tile) as ds:
            for n in index.query(sh.box(*ds.bounds)):
                k = keys[n]
                g = pieces[k]
                box = sh.box(*g.bounds).buffer(0.002)
                w = geometry_window(ds, [box])
                a = ds.read(1, window=w)
                if (a == 255).any():
                    missing.add(k)
                r, c = np.where((a > 0) & (a <= 12))
                if len(r) == 0:
                    continue
                p = g.centroid
                fn = Transformer.from_crs(
                    4326,
                    32700 + int((p.x + 180) // 6) + 1
                    if p.y < 0
                    else 32600 + int((p.x + 180) // 6) + 1,
                    always_xy=True,
                ).transform
                xs, ys = ds.window_transform(w) * (c + 0.5, r + 0.5)
                minima[k] = min(
                    minima[k],
                    float(sh.distance(transform(fn, g), sh.points(*fn(xs, ys))).min()),
                )
    export(
        "water_loss.csv",
        (
            dict(
                id=k,
                year=y,
                near100=int(minima[k, y] <= 100)
                if minima[k, y] <= 100 or (k, y) not in missing
                else None,
                missing=int((k, y) in missing),
            )
            for k, y in sorted(pieces)
        ),
    )


def run(root, cache):
    from . import climateget, modget

    cache = cache.resolve()
    root = root.resolve()
    before = Path.cwd()
    if (root / "expansion").exists():
        raise FileExistsError(
            "A expansão já existe. Use --consolidate para reproduzir a edição."
        )
    try:
        os.chdir(cache)
        import tempfile

        out = Path(tempfile.mkdtemp(prefix="geo-", dir=root))
        init(root, out)
        (cache / "mod").mkdir(exist_ok=True)
        (cache / "weather").mkdir(exist_ok=True)
        climateget.main()
        climate()
        tables()
        hydro(cache)
        for step in [False, True, "third"]:
            modget.main(step)
            provenance(step)
            spectral(step)
        out.rename(root / "expansion")
    finally:
        os.chdir(before)
