"""Água visível por satélite num raio das filiais: turbidez e clorofila relativas, por local e ano.

Só mede o que o Sentinel-2 enxerga: rios e reservatórios com pelo menos 60 m de largura. NDTI e NDCI
são índices ópticos sem calibração com amostras de campo; não medem agrotóxico, nutriente, coliforme
nem água subterrânea, e o que se vê num raio pode vir de outras propriedades.
"""

import csv
import os
from statistics import median

import numpy as np

from . import branches, farms
from .fetch_national import GDAL_ENV, STAC, boa_offset, log, parallel, request, save, write_rows

RADIUS_M = 5000
PIXEL_M = 20
YEARS = range(2019, 2026)
SEASONS = {"cheia (jan-abr)": ("01-01", "04-30"), "seca (jun-set)": ("06-01", "09-30")}
BANDS = ("scl", "green", "red", "rededge1", "swir16")
CLOUDY = (0, 1, 3, 8, 9, 10, 11)  # sem dado, defeito, sombra, nuvens e neve
MIN_PIXELS = 50  # 2 ha
MIN_VALID = 60
WORKERS = 16
FILE = "agua.csv"


def circle(size):
    y, x = np.ogrid[:size, :size]
    c = (size - 1) / 2
    return (x - c) ** 2 + (y - c) ** 2 <= (size / 2) ** 2


def interior(mask):
    """Tira a borda de um pixel, onde água e margem se misturam."""
    out = mask.copy()
    padded = np.pad(mask, 1)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            out &= padded[dy : dy + mask.shape[0], dx : dx + mask.shape[1]]
    return out


def water_values(scl, green, red, edge, swir, offset):
    """(hectares de água, NDTI, NDCI, % do círculo sem nuvem); índices None se há pouca água."""
    green, red, edge, swir = (a.astype(float) + offset for a in (green, red, edge, swir))
    area = circle(scl.shape[0])
    clear = area & ~np.isin(scl, CLOUDY) & (green > 0) & (red > 0) & (edge > 0)
    valid = float(100 * clear.sum() / area.sum())
    # MNDWI > 0: a água barrenta costuma sair como solo na classificação da cena
    water = interior(clear & (green > swir))
    pixels = int(water.sum())
    hectares = pixels * PIXEL_M**2 / 10_000
    if pixels < MIN_PIXELS:
        return hectares, None, None, valid
    ndti = np.median((red[water] - green[water]) / (red[water] + green[water]))
    ndci = np.median((edge[water] - red[water]) / (edge[water] + red[water]))
    return hectares, float(ndti), float(ndci), valid


def read_scene(item, point):
    import rasterio
    from pyproj import Transformer
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds

    size = 2 * RADIUS_M // PIXEL_M
    arrays = []
    for name in BANDS:
        with rasterio.open(item["assets"][name]["href"]) as ds:
            x, y = Transformer.from_crs(4674, ds.crs, always_xy=True).transform(*point)
            window = from_bounds(x - RADIUS_M, y - RADIUS_M, x + RADIUS_M, y + RADIUS_M, ds.transform)
            arrays.append(
                ds.read(1, window=window, out_shape=(size, size), boundless=True, fill_value=0,
                        resampling=Resampling.nearest)
            )
        if name == "scl" and 100 * (~np.isin(arrays[0], CLOUDY))[circle(size)].mean() < MIN_VALID:
            return None
    return arrays


def season_water(http, point, year, season):
    """Cena menos nublada da estação; None se nenhuma servir."""
    a, b = SEASONS[season]
    r = request(
        http.post,
        STAC,
        json={
            "collections": ["sentinel-2-l2a"],
            "intersects": {"type": "Point", "coordinates": list(point)},
            "datetime": f"{year}-{a}T00:00:00Z/{year}-{b}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": 40}},
            "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}],
            "limit": 4,
        },
        timeout=(20, 120),
    )
    for item in r.json()["features"]:
        if any(not item["assets"][n]["href"].startswith("https") for n in BANDS):
            continue
        arrays = read_scene(item, point)
        if arrays is None:
            continue
        hectares, ndti, ndci, valid = water_values(*arrays, boa_offset(item["properties"]))
        if valid >= MIN_VALID:
            return dict(
                site=farms.site_key(*point),
                year=year,
                season=season,
                date=item["properties"]["datetime"][:10],
                water_ha=round(hectares, 1),
                ndti="" if ndti is None else round(ndti, 4),
                ndci="" if ndci is None else round(ndci, 4),
                valid_pct=round(valid, 1),
            )
    return None


def read_rows(folder):
    found = {}
    for path in (folder / FILE, (folder / FILE).with_suffix(".tmp")):
        if path.is_file():
            with path.open(encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    if r.get("valid_pct"):
                        found[r["site"], int(r["year"]), r["season"]] = r
    return list(found.values())


def run(dest, edition, source):
    """Baixa só o que falta; pode ser interrompido e retomado."""
    import requests

    for key, value in GDAL_ENV.items():
        os.environ.setdefault(key, value)
    folder = dest / "territory_sources/national"
    folder.mkdir(parents=True, exist_ok=True)
    sites = farms.locations(dest, edition, source)[0]
    http = requests.Session()
    http.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=WORKERS))
    rows = read_rows(folder)
    done = {(r["site"], int(r["year"]), r["season"]) for r in rows}

    def one(point, year, season):
        return season_water(http, point, year, season)

    jobs = {}
    for s in sites:
        point = (s["lon"], s["lat"])
        for year in YEARS:
            for season in SEASONS:
                if (farms.site_key(*point), year, season) not in done:
                    jobs[f"{s['id']} {year} {season}"] = lambda j=(point, year, season): one(*j)
    for row in parallel(folder, "Água", jobs, WORKERS):
        if row:
            rows.append(row)
            write_rows(folder / FILE, rows)
    if rows and not write_rows(folder / FILE, rows):
        log(folder, "agua.csv bloqueado por outro programa: feche-o e rode de novo")
    return folder


# --- análise ---------------------------------------------------------------


def audited_sites(filiais, sites, distance, join_km):
    """chave do local -> primeiro e último ano auditado e veredito 5.1 por ano."""
    out = {}
    keys = [(farms.site_key(s["lon"], s["lat"]), s) for s in sites]
    cache = {}
    for r in filiais:
        if not r["coordinates"]:
            continue
        if r["coordinates"] not in cache:
            lat, lon = (float(v) for v in r["coordinates"].split(","))
            near = sorted((float(distance(s["lon"], s["lat"], lon, lat)), k) for k, s in keys)
            cache[r["coordinates"]] = near[0][1] if near and near[0][0] <= join_km else None
        key = cache[r["coordinates"]]
        if key:
            x = out.setdefault(key, dict(years=set(), verdicts={}))
            x["years"].add(int(r["year"]))
            x["verdicts"][int(r["year"])] = r["verdict_5_1"]
    return out


def summarise(rows, audited):
    """Por estação e fase: locais, locais-ano com água e medianas; e a variação dentro do local."""
    cells = {(s, p): [] for s in SEASONS for p in branches.PHASES}
    for r in rows:
        x = audited.get(r["site"])
        if x and r["ndti"] != "":
            when = branches.phase(int(r["year"]), min(x["years"]), max(x["years"]))
            cells[r["season"], when].append(r)
    phases = {
        k: dict(
            n=len(v),
            sites=len({r["site"] for r in v}),
            **{m: median(float(r[m]) for r in v) if v else None for m in ("ndti", "ndci", "water_ha")},
        )
        for k, v in cells.items()
    }
    # mesma água, antes e durante: compara cada local consigo mesmo
    paired = {}
    for season in SEASONS:
        for metric in ("ndti", "ndci"):
            by = {}
            for when in ("antes", "durante"):
                for r in cells[season, when]:
                    by.setdefault(r["site"], {}).setdefault(when, []).append(float(r[metric]))
            diffs = [median(d["durante"]) - median(d["antes"]) for d in by.values() if len(d) == 2]
            paired[season, metric] = dict(
                n=len(diffs), up=sum(d > 0 for d in diffs), median=median(diffs) if diffs else None
            )
    verdicts = {}
    for r in rows:
        x = audited.get(r["site"])
        if x and r["ndti"] != "" and int(r["year"]) in x["verdicts"]:
            verdict = x["verdicts"][int(r["year"])] or "SE"
            verdicts.setdefault((r["season"], verdict), []).append(float(r["ndti"]))
    return dict(
        phases=phases,
        paired=paired,
        verdicts={k: dict(n=len(v), ndti=median(v)) for k, v in verdicts.items()},
        audited=len(audited),
        covered=len({r["site"] for r in rows} & set(audited)),
        with_water=len({r["site"] for r in rows if r["ndti"] != ""} & set(audited)),
    )


def page(result):
    br, html = branches.br, branches.html

    def value(v, digits=3):
        return "—" if v is None else br(v, digits)

    phases = html(
        ("Estação", "Fase", "Locais", "Locais-ano", "Turbidez (NDTI)", "Clorofila (NDCI)", "Água visível (ha)"),
        [
            (s, p, c["sites"], c["n"], value(c["ndti"]), value(c["ndci"]), value(c["water_ha"], 1))
            for (s, p), c in result["phases"].items()
        ],
    )
    paired = html(
        ("Estação", "Índice", "Locais comparáveis", "Subiu durante", "Variação mediana"),
        [
            (s, "turbidez" if m == "ndti" else "clorofila", c["n"], c["up"], value(c["median"]))
            for (s, m), c in result["paired"].items()
        ],
    )
    labels = dict(branches.VERDICTS)
    verdicts = html(
        ("Estação", "Veredito 5.1 da matriz", "Locais-ano", "Turbidez mediana"),
        [(s, labels.get(v, v), c["n"], value(c["ndti"])) for (s, v), c in sorted(result["verdicts"].items())],
    )
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Água no entorno</title><style>{branches.STYLE}</style></head><body>
<header><h1>Água visível num raio de {br(RADIUS_M / 1000)} km das filiais</h1><div>Índices ópticos do Sentinel-2, {YEARS[0]} a {YEARS[-1]}. Uso local.</div></header><main>
<div class="stats"><div class="card"><b>{br(result["audited"])}</b>locais de filiais</div>
<div class="card"><b>{br(result["covered"])}</b>com imagem consultada</div>
<div class="card"><b>{br(result["with_water"])}</b>com água visível suficiente</div></div>
<h2>Antes, durante e depois das auditorias</h2><div class="card">{phases}</div>
<h2>O mesmo local, antes x durante</h2><div class="card">{paired}</div>
<h2>Critério 5.1 (qualidade e oferta de água) x turbidez</h2><div class="card">{verdicts}</div>
<h2>Como ler</h2><div class="card"><ul>
<li>Só entram rios e reservatórios com pelo menos 60 m de largura. Córregos e nascentes ficam de fora.</li>
<li>NDTI maior indica água mais turva; NDCI maior indica mais clorofila. São índices relativos, sem calibração com coleta em campo.</li>
<li>O satélite não mede agrotóxico, nitrogênio, fósforo, coliformes, oxigênio dissolvido nem água subterrânea.</li>
<li>O raio inclui outras propriedades e cidades: não dá para atribuir o resultado à filial. Locais vizinhos enxergam a mesma água.</li>
<li>Compare só a mesma estação. “Antes” começa em {YEARS[0]}, então tem poucos anos.</li>
</ul></div></main></body></html>"""


def report(folder, filiais, sites, distance, join_km, target):
    """Grava a página se já houver imagens baixadas; devolve se gravou."""
    rows = read_rows(folder)
    if not rows:
        return False
    result = summarise(rows, audited_sites(filiais, sites, distance, join_km))
    save(target / "Analise_agua.html", page(result))
    return True
