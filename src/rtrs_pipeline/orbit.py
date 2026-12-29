"""Independent spatial screening. No parcel assignment or score updates."""

import base64
import io
import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import fitz
import numpy as np
import pyogrio.raw
import rasterio as rio
import requests
import shapely as sh
from PIL import Image, ImageDraw
from pyproj import Transformer
from rasterio.features import geometry_mask, geometry_window
from rasterio.windows import Window
from shapely.ops import transform

from . import territory as t
from . import territory_sources as src
from .storage import write
from .synthesis import digest, require

CAR = re.compile(
    r"(?<![a-z0-9])MT\s*-\s*(5107925|5106224)\s*-\s*((?:[0-9A-F][.\s]*){31}[0-9A-F])(?![0-9A-F])",
    re.IGNORECASE,
)
UTM = Transformer.from_crs(4674, 32721, always_xy=True).transform
TILES = ["XE", "XF", "XG", "WF", "WG"]
SOURCES = Path(__file__).with_name("orbit.json")
URLS = json.loads(SOURCES.read_bytes())
YEARS = range(2017, 2026)


def ids(text):
    return {
        "MT-" + m[1] + "-" + re.sub(r"[.\s]", "", m[2]).upper()
        for m in CAR.finditer(text)
    }


def declared(text):
    text = "".join(
        c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)
    )
    out = {}
    for m in CAR.finditer(text):
        code = next(iter(ids(m[0])))
        a = re.match(
            r"\s*:?\s*(?:AREA\s+DE\s+)?([0-9.]+,[0-9]{1,5})\s*ha\b",
            text[m.end() :],
            re.IGNORECASE,
        )
        if a:
            out[code] = float(a[1].replace(".", "").replace(",", "."))
        else:
            out.setdefault(code, None)
    return out


def scan(folder):
    seen = set()
    refs = []
    for pdf in sorted(folder.rglob("*")):
        if pdf.suffix.lower() != ".pdf":
            continue
        key = digest(pdf)
        if key in seen:
            continue
        seen.add(key)
        with fitz.open(pdf) as doc:
            for page in doc:
                for k, ha in sorted(declared(page.get_text()).items()):
                    refs.append(
                        {
                            "car": k,
                            "doc_ha": ha,
                            "pdf": pdf.name,
                            "page": page.number + 1,
                            "sha256": key,
                        }
                    )
    return refs, seen


def fetch(cache):
    urls = {
        **URLS,
        **{
            k: v
            for k, v in src.URLS.items()
            if k.endswith(".geojson")
            or k[:4].isdigit()
            and int(k[:4]) in YEARS
            and k.endswith(".zip")
        },
    }

    def one(k):
        p = cache / k
        if not p.exists():
            print("Fonte pública ·", k, flush=True)
            with TemporaryDirectory(dir=cache) as tmp:
                f = Path(tmp) / k
                for attempt in range(3):
                    try:
                        with (
                            requests.get(urls[k], stream=True, timeout=(25, 180)) as r,
                            f.open("wb") as out,
                        ):
                            r.raise_for_status()
                            for b in r.iter_content(524288):
                                out.write(b)
                        if k.endswith(".tif"):
                            with rio.open(f) as ds:
                                require(ds.crs.to_epsg() == 32721, "cena inválida")
                        elif k.endswith(".gpkg"):
                            pyogrio.read_info(f)
                        elif k.endswith(".zip"):
                            require(src.zipfile.is_zipfile(f), "ZIP inválido")
                        else:
                            src.check_layer(json.loads(f.read_bytes()))
                        f.replace(p)
                        break
                    except (OSError, ValueError, requests.RequestException):
                        if attempt == 2:
                            raise
        return k, {"url": urls[k], "sha256": digest(p), "bytes": p.stat().st_size}

    cache.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(3) as ex:
        return dict(ex.map(one, urls))


def layers(cache, geo, docs):
    matches = []
    plots = {}
    want = {r["car"] for r in docs}
    pts = [sh.Point(p["lon"], p["lat"]) for p in geo["points"]]
    for k in ("car3", "h5106224", "h5107925"):
        d = json.loads((cache / k).read_bytes())
        src.check_layer(d)
        features = d["features"]
        require(len({x["id"] for x in features}) == len(features), "SICAR duplicado")
        if k == "car3":
            gs = [sh.geometry.shape(x["geometry"]) for x in features]
            tree = sh.STRtree(gs)
            for i, p in enumerate(pts):
                found = sorted(int(j) for j in tree.query(p, predicate="intersects"))
                for j in found or [None]:
                    x = features[j] if j is not None else None
                    a = x["properties"] if x else {}
                    code = a.get("cod_imovel")
                    matches.append(
                        {
                            "point": f"P{i + 1:02d}",
                            "coord": geo["points"][i]["id"],
                            "car": code,
                            "status": a.get("status_imovel"),
                            "created": a.get("dat_criacao"),
                            "active": sum(
                                features[h]["properties"]["status_imovel"] == "AT"
                                for h in found
                            ),
                            "other": sum(
                                features[h]["properties"]["status_imovel"]
                                not in ("AT", "CA")
                                for h in found
                            ),
                        }
                    )
                    if x and a["status_imovel"] == "AT":
                        plots[x["id"]] = x
        for x in features:
            if x["properties"]["cod_imovel"] in want:
                plots[x["id"]] = x
    return matches, plots


def scars(cache):
    polys = []
    for k in URLS:
        if not k.endswith(".gpkg"):
            continue
        meta, _, wkb, arr = pyogrio.raw.read(cache / k, columns=["year"])
        require(
            meta["crs"] == "EPSG:4326" and all(int(y) == 2024 for y in arr[0]),
            "AQ30m inválido",
        )
        for g in sh.from_wkb(wkb):
            if g is not None and g.intersects(sh.box(*src.BOX)):
                polys.append(sh.make_valid(transform(t.PROJECT, g)))
    require(len(polys) > 0, "sem camada AQ30m")
    return sh.STRtree(polys)


def index(a, b):
    return np.divide(
        a - b, a + b, out=np.full_like(a, np.nan, dtype=float), where=(a + b) > 0
    )


def inside(mask):
    return np.lib.stride_tricks.sliding_window_view(np.pad(mask, 1), (3, 3)).all(
        axis=(-2, -1)
    )


def median(values, mask, n=1):
    v = values[mask & np.isfinite(values)]
    return round(float(np.median(v)), 5) if len(v) >= n else None


def scene(cache, tile, g, prefix, target):
    bands = {}
    with rio.open(cache / (prefix + tile + "scl.tif")) as ds:
        win = geometry_window(ds, [g], pad_x=27, pad_y=27)
        aff = ds.window_transform(win)
        scl = ds.read(1, window=win)
    for k in ("green", "red", "nir", "swir16", "swir22"):
        with rio.open(cache / (prefix + tile + k + ".tif")) as ds:
            m = 2 if k in ("red", "green", "nir") else 1
            w = Window(*(v * m for v in win.flatten()))
            require(
                ds.crs.to_epsg() == 32721
                and ds.window_transform(w) * rio.Affine.scale(m) == aff,
                "grade incompatível",
            )
            a = ds.read(1, window=w).astype("float32")
            if m == 2:
                a = a.reshape(scl.shape[0], 2, scl.shape[1], 2).mean((1, 3))
            bands[k] = a
    mask = geometry_mask([g], scl.shape, aff, invert=True)
    red, green, nir, swir, swir2 = [
        bands[k] for k in ("red", "green", "nir", "swir16", "swir22")
    ]
    quality = np.isin(scl, [4, 5, 6]) & np.logical_and.reduce(
        [x > 0 for x in bands.values()]
    )
    valid = mask & quality
    water = quality & (scl == 6) & (index(green, swir) > 0)
    wet = mask & water
    outer = geometry_mask([g.buffer(500)], scl.shape, aff, invert=True) & ~mask
    outer_core = inside(water & outer)
    core = inside(wet)
    land = valid & (scl != 6)
    ndti = index(red, green)
    nbr = index(nir, swir2)
    layers = dict(
        **bands,
        scl=scl,
        zone=mask.astype(int) + outer * 2,
        quality=quality,
        water=water,
        core=core | outer_core,
    )
    with rio.open(
        target,
        "w",
        driver="GTiff",
        height=scl.shape[0],
        width=scl.shape[1],
        count=len(layers),
        dtype="float32",
        crs=32721,
        transform=aff,
        compress="deflate",
        predictor=3,
    ) as raster:
        for j, (name, array) in enumerate(layers.items(), 1):
            raster.write(array.astype("float32"), j)
            raster.set_band_description(j, name)
    img = np.clip(np.stack([nir, red, green], axis=-1) * 0.06, 0, 255).astype("uint8")
    img[~mask] //= 3
    img[outer & water] = [112, 139, 166]
    img[mask & ~valid] = [130, 130, 130]
    img[wet] = [55, 193, 250]
    img[core] = [0, 73, 181]
    pic = Image.fromarray(img)
    pen = ImageDraw.Draw(pic)
    for poly in sh.get_parts(g):
        if poly.geom_type == "Polygon":
            for ring in [poly.exterior, *poly.interiors]:
                pen.line([(~aff) * (x, y) for x, y in ring.coords], fill="#ffe485")
    pic.thumbnail((450, 450))
    buf = io.BytesIO()
    pic.save(buf, "PNG")
    return (
        {
            "outer_core": int(outer_core.sum()),
            "outer_ndti": median(ndti, outer_core, 9),
            "outer_water_ha": round(float((water & outer).sum()) * 0.04, 2),
            "valid_pct": round(100 * int(valid.sum()) / int(mask.sum()), 2),
            "water_ha": round(float(wet.sum()) * 0.04, 2),
            "core_pixels": int(core.sum()),
            "ndti": median(ndti, core, 9),
            "ndvi": median(index(nir, red), land),
        },
        land,
        nbr,
        core,
        ndti,
        base64.b64encode(buf.getvalue()).decode(),
        aff,
        outer_core,
    )


def optical(cache, g, tiles, tmp, uid):
    g = transform(UTM, g)
    candidates = [k for k, b in tiles.items() if b.contains(g.buffer(540))]
    if not candidates:
        return [], {}, {}
    tile = max(candidates, key=lambda k: tiles[k].boundary.distance(g))
    first, last = [
        scene(cache, tile, g, p, tmp / (uid + "_" + date + ".tif"))
        for p, date in (("", "20240729"), ("sep", "20240917"))
    ]
    require(first[6] == last[6], "grades distintas")
    land = first[1] & last[1]
    core = first[3] & last[3]
    delta = first[2] - last[2]
    change = {
        "tile": tile,
        "paired_outer": int((first[7] & last[7]).sum()),
        "delta_outer": median(last[4] - first[4], first[7] & last[7], 9),
        "dnbr": median(delta, land),
        "paired_land_ha": round(int(land.sum()) * 0.04, 2),
        "paired_core": int(core.sum()),
        "delta_ndti": median(last[4] - first[4], core, 9),
    }
    return (
        [
            dict(date=d, **v[0])
            for d, v in zip(("2024-07-29", "2024-09-17"), (first, last), strict=True)
        ],
        change,
        {"jul": first[5], "sep": last[5]},
    )


def evaluate(cache, geo, folder, tmp):
    docs, seen = scan(folder)
    require(
        len(seen) >= len({r["block"].split("#")[0] for r in geo["links"]}),
        "acervo incompleto",
    )
    require(
        {r["block"].split("#")[0][7:] for r in geo["links"]} <= seen,
        "PDFs do piloto ausentes",
    )
    matches, plots = layers(cache, geo, docs)
    print("Pares e polígonos", len(matches), len(plots), flush=True)
    aq = scars(cache)
    prodes = t.deforestation(cache)
    fires = {y: np.array(a).T for y, a in src.fires(cache, 2017)}
    tiles = {}
    for tile in TILES:
        with rio.open(cache / (tile + "scl.tif")) as ds:
            tiles[tile] = sh.box(*ds.bounds)
    parcels = []
    annual = []
    images = {}
    obs = []
    shapes = []
    events = []
    inverse = Transformer.from_crs(
        "+proj=laea +lat_0=-13 +lon_0=-56 +ellps=GRS80 +units=m", 4674, always_xy=True
    ).transform
    for j, (k, x) in enumerate(sorted(plots.items()), 1):
        p = x["properties"]
        car = p["cod_imovel"]
        uid = f"I{j:02d}"
        geom = sh.make_valid(sh.geometry.shape(x["geometry"]))
        projected = transform(t.PROJECT, geom)
        refs = [
            r for r in matches if r["car"] == car and k.startswith("sicar_imoveis_mt.")
        ]
        print("Sentinel-2", uid, "/", len(plots), flush=True)
        records, change, pics = optical(cache, geom, tiles, tmp, uid)
        images[uid] = pics
        obs.extend(dict(uid=uid, **r) for r in records)
        scars_ha = t.area(projected, aq)
        for kind, year, tree in [
            ("AQ30m", 2024, aq),
            *(("PRODES", y, prodes[y]) for y in YEARS),
        ]:
            idx = tree.query(projected, predicate="intersects")
            if len(idx):
                geom_event = sh.union_all(
                    sh.intersection(tree.geometries[idx], projected)
                )
                if geom_event.area:
                    events.append(
                        {
                            "type": "Feature",
                            "geometry": sh.geometry.mapping(
                                transform(inverse, geom_event)
                            ),
                            "properties": {
                                "uid": uid,
                                "layer": kind,
                                "year": year,
                                "ha": geom_event.area / 10000,
                            },
                        }
                    )
        parcels.append(
            dict(
                uid=uid,
                car=car,
                source_id=k,
                status=p["status_imovel"],
                created=p["dat_criacao"][:10],
                place=p["municipio"],
                declared=p["area"],
                area_ha=round(projected.area / 10000, 3),
                points=", ".join(r["point"] for r in refs),
                direct=any(r["car"] == car for r in docs),
                area_match=any(
                    r["car"] == car
                    and r["doc_ha"]
                    and abs(r["doc_ha"] - p["area"]) < 0.00005
                    for r in docs
                ),
                overlap=any(r["active"] > 1 or r["other"] for r in refs),
                aq30_ha=scars_ha or None,
                **{
                    v: change.get(v)
                    for v in (
                        "tile",
                        "paired_outer",
                        "delta_outer",
                        "dnbr",
                        "paired_land_ha",
                        "paired_core",
                        "delta_ndti",
                    )
                },
            )
        )
        shapes.append(
            {
                "type": "Feature",
                "geometry": sh.geometry.mapping(geom),
                "properties": parcels[-1],
            }
        )
        for y in YEARS:
            annual.append(
                {
                    "uid": uid,
                    "year": y,
                    "prodes_ha": t.area(projected, prodes[y]),
                    "fires": int(sh.contains_xy(geom, *fires[y]).sum()),
                }
            )
    (tmp / "changes.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": events}), encoding="utf8"
    )
    return {
        "pdf_count": len(seen),
        "parcels": parcels,
        "annual": annual,
        "images": images,
        "observations": obs,
        "documents": docs,
        "matches": matches,
    }, {"type": "FeatureCollection", "features": shapes}


def build(root, folder):
    base = root / "territory"
    key = (base / "LATEST").read_text().strip()
    require(re.fullmatch("[a-f0-9]{16}", key), "piloto ausente")
    edition = base / key
    require(digest(edition / "manifest.json")[:16] == key, "piloto alterado")
    m = json.loads((edition / "manifest.json").read_bytes())
    require(
        m["files"]["geo.json"] == digest(edition / "geo.json"), "geografia alterada"
    )
    syn = root / "full_review/synthesis"
    require(
        (syn / "LATEST").read_text().strip() == m["edition"]
        and digest(syn / m["edition"] / "manifest.json") == m["synthesis"],
        "refaça --territory",
    )
    cache = root.parent / "territory_sources"
    inputs = fetch(cache)

    out = edition / "orbit"
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as d:
        tmp = Path(d) / "result"
        tmp.mkdir()
        data, shapes = evaluate(
            cache, json.loads((edition / "geo.json").read_bytes()), folder, tmp
        )
        for name in ("parcels", "annual", "observations", "documents", "matches"):
            rows = data[name]
            write(
                tmp / (name + ".csv"),
                rows,
                list(rows[0]) if rows else ["car", "pdf", "page", "sha256"],
            )
        for name, obj in [("orbit.json", data), ("perimeters.geojson", shapes)]:
            (tmp / name).write_text(json.dumps(obj, allow_nan=False), encoding="utf8")
        meta = {
            "territory": key,
            "inputs": inputs,
            "code": {
                p.name: digest(p)
                for p in [Path(__file__), SOURCES, Path(t.__file__), Path(src.__file__)]
            },
            "files": {f.name: digest(f) for f in sorted(tmp.iterdir())},
        }
        manifest = tmp / "manifest.json"
        manifest.write_text(json.dumps(meta, indent=2), encoding="utf8")
        stamp = digest(manifest)[:16]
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
