"""Baixa malha municipal (IBGE), PRODES (INPE) e NDVI (Sentinel-2) para os locais auditados.

Roda na máquina com internet. Cada item fica em cache; rodar de novo completa o que falhou.
Coordenadas dos locais são enviadas como recorte aos serviços públicos consultados.
"""

import csv
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np

from . import farms
from .integrity import require

MESH = (
    "https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR?formato=application/vnd.geo%2Bjson"
    "&qualidade=intermediaria&intrarregiao=municipio"
)
WFS = "https://terrabrasilis.dpi.inpe.br/geoserver/ows"
STAC = "https://earth-search.aws.element84.com/v1/search"
BIOMES = ("amazon", "cerrado", "mata-atlantica", "caatinga", "pampa", "pantanal")
NDVI_YEARS = range(2019, 2026)
SEASONS = {"safra (jan-fev)": ("01-01", "02-28"), "seca (ago)": ("08-01", "08-31")}
PAGE_LIMIT = 40  # subdivisões máximas de um recorte


def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def fetch_mesh(http, folder):
    path = folder / "br_municipios.geojson"
    if path.is_file():
        return
    r = http.get(MESH, timeout=(20, 300))
    r.raise_for_status()
    doc = r.json()
    require(len(doc["features"]) >= 5500, "malha municipal incompleta")
    save(path, json.dumps(doc))


def biome_layers(xml):
    """Uma camada anual de incremento por bioma; falha se faltar algum."""
    names = re.findall(r"<(?:\w+:)?Name>\s*(prodes-[a-z-]+-nb:yearly_deforestation\w*)\s*<", xml)
    out = {}
    for biome in BIOMES:
        options = [n for n in names if n.startswith(f"prodes-{biome}-nb:")]
        options = [n for n in options if n.endswith(("yearly_deforestation", "yearly_deforestation_biome"))]
        if options:
            out[biome] = max(options, key=len)
    require(
        len(out) == len(BIOMES),
        "camadas PRODES não encontradas para: " + ", ".join(sorted(set(BIOMES) - set(out))),
    )
    return out


def wfs_features(http, layer, box, budget=PAGE_LIMIT):
    """Feições do recorte; divide o recorte quando o servidor trunca a resposta."""
    r = http.get(
        WFS,
        params=dict(
            service="WFS",
            version="2.0.0",
            request="GetFeature",
            typeNames=layer,
            outputFormat="application/json",
            srsName="EPSG:4674",
            CQL_FILTER=(
                f"BBOX(geom,{box[0]:.5f},{box[1]:.5f},{box[2]:.5f},{box[3]:.5f})"
                f" AND year BETWEEN {farms.YEARS[0]} AND {farms.YEARS[-1]}"
            ),
        ),
        timeout=(20, 300),
    )
    r.raise_for_status()
    doc = r.json()
    matched = doc.get("numberMatched")
    require(isinstance(matched, int), "resposta WFS sem contagem")
    if matched == len(doc["features"]):
        return {f["id"]: f for f in doc["features"]}
    require(budget > 0, "recorte grande demais para o servidor")
    mx, my = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    out = {}
    for part in (
        (box[0], box[1], mx, my),
        (mx, box[1], box[2], my),
        (box[0], my, mx, box[3]),
        (mx, my, box[2], box[3]),
    ):
        out.update(wfs_features(http, layer, part, budget // 4))
    return out


def fetch_prodes(http, folder, site, layers):
    path = folder / f"prodes_{farms.site_key(site['lon'], site['lat'])}.geojson"
    if path.is_file():
        return
    box = [float(v) for v in farms.bbox(site["lon"], site["lat"], max(farms.RADII) + 1)]
    found = []
    for layer in layers.values():
        # Uma camada que falha interrompe o local: cobertura parcial viraria zero falso.
        found += wfs_features(http, layer, box).values()
    save(path, json.dumps({"type": "FeatureCollection", "bbox_requested": box, "features": found}))


def ndvi_value(red, nir, scl, offset):
    """NDVI mediano dos pixels de solo, vegetação e água, e a fração válida."""
    red, nir = red.astype(float) + offset, nir.astype(float) + offset
    good = np.isin(scl, (4, 5, 6)) & (red > 0) & (nir > 0)
    if not good.size or not good.any():
        return None, 0.0
    return float(np.median((nir[good] - red[good]) / (nir[good] + red[good]))), float(100 * good.mean())


def boa_offset(props):
    """Desloca -1000 só quando a cena é da linha de base 04.00+ e ainda não foi corrigida."""
    if props.get("earthsearch:boa_offset_applied"):
        return 0
    return -1000 if str(props.get("s2:processing_baseline", "0")) >= "04.00" else 0


def read_scene(item, site):
    import rasterio
    from pyproj import Transformer
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds

    arrays = []
    for name in ("red", "nir", "scl"):
        with rasterio.open(item["assets"][name]["href"]) as ds:
            x, y = Transformer.from_crs(4674, ds.crs, always_xy=True).transform(site["lon"], site["lat"])
            window = from_bounds(x - 1000, y - 1000, x + 1000, y + 1000, ds.transform)
            arrays.append(
                ds.read(
                    1,
                    window=window,
                    out_shape=(200, 200),
                    boundless=True,
                    fill_value=0,
                    resampling=Resampling.nearest,
                )
            )
    return arrays


def site_ndvi(http, site):
    rows = []
    for year in NDVI_YEARS:
        for season, (a, b) in SEASONS.items():
            r = http.post(
                STAC,
                json={
                    "collections": ["sentinel-2-l2a"],
                    "intersects": {"type": "Point", "coordinates": [site["lon"], site["lat"]]},
                    "datetime": f"{year}-{a}T00:00:00Z/{year}-{b}T23:59:59Z",
                    "query": {"eo:cloud_cover": {"lt": 60}},
                    "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}],
                    "limit": 4,
                },
                timeout=(20, 120),
            )
            r.raise_for_status()
            for item in r.json()["features"]:
                red, nir, scl = read_scene(item, site)
                value, valid = ndvi_value(red, nir, scl, boa_offset(item["properties"]))
                if value is not None and valid >= 60:
                    rows.append(
                        dict(
                            site=farms.site_key(site["lon"], site["lat"]),
                            year=year,
                            season=season,
                            date=item["properties"]["datetime"][:10],
                            ndvi=round(value, 3),
                            valid_pct=round(valid, 1),
                        )
                    )
                    break
    return rows


def parallel(label, jobs, workers):
    failures = []
    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(fn): name for name, fn in jobs.items()}
        for i, future in enumerate(as_completed(futures), 1):
            try:
                yield future.result()
                print(f"{label} {i}/{len(jobs)} · {futures[future]}", flush=True)
            except Exception as error:  # um local com falha não derruba os demais
                failures.append(f"{futures[future]}: {error}")
                print(f"{label} {i}/{len(jobs)} · {futures[future]} FALHOU: {error}", flush=True)
    if failures:
        print(f"{label}: {len(failures)} falha(s). Rode de novo para completar.", flush=True)


def run(dest, edition, source):
    import requests

    folder = dest / "territory_sources/national"
    folder.mkdir(parents=True, exist_ok=True)
    http = requests.Session()
    sites = farms.locations(dest, edition, source)[0]
    print(f"{len(sites)} locais citados em auditorias", flush=True)

    try:
        fetch_mesh(http, folder)
        print("Malha municipal pronta", flush=True)
    except Exception as error:
        print(f"Malha municipal FALHOU: {error}", flush=True)

    try:
        r = http.get(WFS, params=dict(service="WFS", version="2.0.0", request="GetCapabilities"), timeout=(20, 180))
        r.raise_for_status()
        layers = biome_layers(r.text)
        jobs = {s["id"]: (lambda s=s: fetch_prodes(http, folder, s, layers)) for s in sites}
        list(parallel("PRODES", jobs, 3))
    except Exception as error:
        print(f"PRODES FALHOU: {error}", flush=True)

    path = folder / "ndvi.csv"
    rows = []
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    done = {r["site"] for r in rows}
    jobs = {
        s["id"]: (lambda s=s: site_ndvi(http, s))
        for s in sites
        if farms.site_key(s["lon"], s["lat"]) not in done
    }
    for new in parallel("NDVI", jobs, 6):
        rows += new
        if rows:
            with path.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
    return folder
