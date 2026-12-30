"""Camadas geográficas recalculadas das fontes brutas, só com numpy.

Refaz os números territoriais sem shapely/pyproj e os confronta com a edição
territorial anterior. Entradas: outputs/observatorio/territory_sources.
"""

import csv
import io
import json
import zipfile
from collections import Counter, defaultdict

import numpy as np

from . import territory_sources as src
from .integrity import digest, latest, require

YEARS = range(2017, 2026)
A, E2 = 6378137.0, 0.00669438002290  # GRS80
DLAT = 0.00027  # ~30 m entre linhas de varredura
GRID = 0.5  # graus, densidade nacional de focos
UF = {
    name.replace("_", " "): code
    for code, name in (
        x.split(":")
        for x in """AC:ACRE AL:ALAGOAS AP:AMAPÁ AM:AMAZONAS BA:BAHIA CE:CEARÁ DF:DISTRITO_FEDERAL
    ES:ESPÍRITO_SANTO GO:GOIÁS MA:MARANHÃO MT:MATO_GROSSO MS:MATO_GROSSO_DO_SUL MG:MINAS_GERAIS
    PA:PARÁ PB:PARAÍBA PR:PARANÁ PE:PERNAMBUCO PI:PIAUÍ RJ:RIO_DE_JANEIRO RN:RIO_GRANDE_DO_NORTE
    RS:RIO_GRANDE_DO_SUL RO:RONDÔNIA RR:RORAIMA SC:SANTA_CATARINA SP:SÃO_PAULO SE:SERGIPE
    TO:TOCANTINS""".split()
    )
}


def polygons(geometry):
    """Lista de polígonos, cada um como lista de anéis (externo e buracos)."""
    kind, c = geometry["type"], geometry["coordinates"]
    require(kind in ("Polygon", "MultiPolygon"), "geometria não suportada")
    return [c] if kind == "Polygon" else c


def intervals(shapes, lat0, rows):
    """Intervalos (linha, x0, x1) cobertos por cada polígono, regra par-ímpar."""
    edges, owner = [], []
    for i, rings in enumerate(shapes):
        for ring in rings:
            a = np.asarray(ring, dtype=float)
            if len(a) > 1:
                edges.append(np.column_stack([a[:-1], a[1:]]))
                owner.append(np.full(len(a) - 1, i))
    empty = np.empty(0, int), np.empty(0), np.empty(0)
    if not edges:
        return empty
    x0, y0, x1, y1 = np.concatenate(edges).T
    owner = np.concatenate(owner)
    lo, hi = np.minimum(y0, y1), np.maximum(y0, y1)
    first = np.clip(np.ceil((lo - lat0) / DLAT - 0.5), 0, rows).astype(int)
    last = np.clip(np.ceil((hi - lat0) / DLAT - 0.5), 0, rows).astype(int)
    n = last - first
    e = np.repeat(np.arange(len(n)), n)
    if not len(e):
        return empty
    row = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n) + first[e]
    y = lat0 + (row + 0.5) * DLAT
    x = x0[e] + (y - y0[e]) * (x1[e] - x0[e]) / (y1[e] - y0[e])
    order = np.lexsort((x, row, owner[e]))
    row, x = row[order], x[order]
    require(len(x) % 2 == 0 and np.array_equal(row[::2], row[1::2]), "anel aberto")
    return row[::2], x[::2], x[1::2]


def union(row, a, b):
    """Une intervalos sobrepostos dentro de cada linha."""
    if not len(row):
        return row, a, b
    order = np.lexsort((a, row))
    row, a, b = row[order], a[order], b[order]
    shift = row * 1000.0  # separa as linhas no eixo x (graus < 1000)
    reach = np.maximum.accumulate(b + shift)
    start = np.r_[True, (a + shift)[1:] > reach[:-1]]
    i = np.flatnonzero(start)
    return row[i], a[i], np.maximum.reduceat(b + shift, i) - shift[i]


def intersect(p, q):
    """Interseção de duas coberturas já unidas."""
    row = np.r_[p[0], q[0]]
    x = np.r_[p[1], q[1]] + row * 1000.0
    y = np.r_[p[2], q[2]] + row * 1000.0
    pos = np.r_[x, y]
    step = np.r_[np.ones(len(x)), -np.ones(len(y))]
    order = np.argsort(pos, kind="stable")
    pos, depth = pos[order], np.cumsum(step[order])
    i = np.flatnonzero(depth[:-1] == 2)
    r = np.floor((pos[i] + 500) / 1000).astype(int)
    return r, pos[i] - r * 1000.0, pos[i + 1] - r * 1000.0


def hectares(cover, lat0):
    """Área no elipsoide dos intervalos cobertos."""
    row, a, b = cover
    phi = np.radians(lat0 + (row + 0.5) * DLAT)
    w = 1 - E2 * np.sin(phi) ** 2
    parallel = A / np.sqrt(w) * np.cos(phi)
    meridian = A * (1 - E2) / w**1.5
    return float(np.sum(np.radians(b - a) * parallel * meridian * np.radians(DLAT))) / 1e4


def inside(points, rings):
    """Pontos dentro de um polígono (par-ímpar, vetorizado)."""
    pts = np.asarray(points, dtype=float)
    hit = np.zeros(len(pts), bool)
    for ring in rings:
        a = np.asarray(ring, dtype=float)
        box = np.all((pts >= a.min(0)) & (pts <= a.max(0)), axis=1)
        x, y = pts[box].T
        odd = np.zeros(len(x), bool)
        for (x0, y0), (x1, y1) in zip(a[:-1], a[1:], strict=True):
            if y0 != y1:
                odd ^= ((y0 > y) != (y1 > y)) & (x < (x1 - x0) * (y - y0) / (y1 - y0) + x0)
        hit[box] ^= odd
    return hit


def simplify(ring, tolerance):
    """Douglas-Peucker."""
    a = np.asarray(ring, dtype=float)
    keep = np.zeros(len(a), bool)
    mid = len(a) // 2
    keep[[0, mid, -1]] = True
    stack = [(0, mid), (mid, len(a) - 1)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        d, p = a[j] - a[i], a[i + 1 : j] - a[i]
        norm = np.hypot(*d)
        far = np.hypot(*p.T) if norm == 0 else np.abs(d[0] * p[:, 1] - d[1] * p[:, 0]) / norm
        k = int(far.argmax())
        if far[k] > tolerance:
            k += i + 1
            keep[k] = True
            stack += [(i, k), (k, j)]
    return [[round(float(x), 4), round(float(y), 4)] for x, y in a[keep]]


def national(cache):
    """Focos do satélite de referência por célula de 0,5° e por ano."""
    cells, totals, states = {}, {}, defaultdict(list)
    for y in YEARS:
        count = Counter()
        with zipfile.ZipFile(cache / f"{y}.zip") as z:
            (name,) = [n for n in z.namelist() if n.endswith(".csv")]
            with z.open(name) as f:
                reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig"))
                header = next(reader)
                require(header[2:4] == ["lat", "lon"], "colunas INPE alteradas")
                state = header.index("estado")
                for i, row in enumerate(r for r in reader if r):
                    lat, lon = float(row[2]), float(row[3])
                    count[int(np.floor(lon / GRID)), int(np.floor(lat / GRID))] += 1
                    if y == 2024 and i % 20 == 0 and row[state] in UF:
                        states[UF[row[state]]].append((lon, lat))
        cells[y] = [[i * GRID, j * GRID, n] for (i, j), n in sorted(count.items())]
        totals[y] = sum(count.values())
        print(f"INPE {y} · {totals[y]} focos", flush=True)
    labels = {k: [round(float(v), 2) for v in np.median(p, axis=0)] for k, p in states.items()}
    return {"cell": GRID, "cells": cells, "totals": totals, "states": labels}


def build(dest, edition):
    """Recalcula as camadas e devolve dados de mapa e tabela de conferência."""
    cache = dest / "territory_sources"
    previous, manifest = latest(edition / "territory")
    require(digest(previous / "geo.json") == manifest["files"]["geo.json"], "geo.json alterado")
    old = json.loads((previous / "geo.json").read_bytes())
    for name, record in manifest["inputs"].items():
        require(digest(cache / name) == record["sha256"], "fonte divergente · " + name)

    bounds = {}
    for code in src.PLACES:
        (feature,) = json.loads((cache / f"{code}.json").read_bytes())["features"]
        require(feature["properties"]["codarea"] == code, "código IBGE inesperado")
        bounds[code] = polygons(feature["geometry"])
    outer = [np.asarray(p[0]) for code in bounds for p in bounds[code]]
    every = np.concatenate(outer)
    # Largura do recorte das fontes; altura dos municípios, com margem.
    extent = [src.BOX[0], every[:, 1].min() - 0.12, src.BOX[2], every[:, 1].max() + 0.12]

    lat0 = src.BOX[1] - 1
    rows = int((src.BOX[3] + 1 - lat0) / DLAT)
    place = {c: union(*intervals(b, lat0, rows)) for c, b in bounds.items()}
    municipal_ha = {c: round(hectares(v, lat0), 1) for c, v in place.items()}

    by_year = defaultdict(list)
    for layer in src.LAYERS:
        doc = json.loads((cache / (layer.split(":")[0] + ".geojson")).read_bytes())
        src.check_layer(doc)
        for f in doc["features"]:
            by_year[f["properties"]["year"]] += polygons(f["geometry"])
    require(set(YEARS) <= set(by_year), "PRODES sem série completa")
    prodes, shapes = {}, {}
    for y in YEARS:
        cover = union(*intervals(by_year[y], lat0, rows))
        for code, v in place.items():
            prodes[code, y] = hectares(intersect(cover, v), lat0)
        drawn = []
        for rings in by_year[y]:
            a = np.asarray(rings[0])
            lo, hi = a.min(0), a.max(0)
            if (hi < extent[:2]).any() or (lo > extent[2:]).any() or (hi - lo).max() < 0.003:
                continue
            drawn.append(simplify(rings[0], 0.0012))
        shapes[y] = drawn
        print(f"PRODES {y} · {len(by_year[y])} polígonos", flush=True)

    fires, points = {}, {}
    for y, pts in src.fires(cache):
        for code, b in bounds.items():
            fires[code, y] = int(sum(inside(pts, p).sum() for p in b))
        if y in YEARS:
            a = np.asarray(pts)
            a = a[np.all((a >= extent[:2]) & (a <= extent[2:]), axis=1)]
            points[y] = np.round(a, 3).tolist()

    production = src.pam(json.loads((cache / "soja.json").read_bytes()))
    cover = src.landcover(cache)
    checks = []
    for row in old["annual"]:
        code, y = row["code"], row["year"]
        pairs = [("fires", fires.get((code, y))), ("prodes_ha", prodes.get((code, y)))]
        pairs += [(k, production.get((code, y), {}).get(k)) for k in ("planted_ha", "harvest_ha", "tonnes", "kg_ha")]
        pairs += [(k, round(cover[code, y][k], 2)) for k in ("native_ha", "water_ha", "soy_map_ha", "mapped_ha")]
        for key, new in pairs:
            before = row[key]
            if before is None and new is None:
                continue
            require(before is not None and new is not None, f"lacuna divergente · {key} {code} {y}")
            diff = abs(new - before)
            checks.append(
                dict(
                    variable=key,
                    code=code,
                    year=y,
                    previous=before,
                    recomputed=round(new, 2),
                    difference_pct=round(100 * diff / before, 4) if before else 0.0,
                )
            )

    data = {
        "extent": [round(float(v), 4) for v in extent],
        "places": src.PLACES,
        "boundaries": {c: [simplify(p[0], 0.002) for p in b] for c, b in bounds.items()},
        "municipal_ha": municipal_ha,
        "prodes": shapes,
        "fires": points,
        "annual": old["annual"],
        "rings": old["rings"],
        "points": [
            dict(p, id=f"P{i + 1:02d}", key=p["id"]) for i, p in enumerate(old["points"])
        ],
        "crosswalk": old["crosswalk"],
        "brazil": national(cache),
        "sources": {k: v["sha256"] for k, v in manifest["inputs"].items()},
        "territory_edition": previous.name,
    }
    return data, checks
