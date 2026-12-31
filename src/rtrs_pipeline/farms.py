"""Entorno de cada local citado em auditoria: focos, PRODES e NDVI por raio.

Um local é um grupo de coordenadas a até 1 km umas das outras. Não delimita a fazenda.
Só numpy. O que falta baixar fica como nulo, nunca como zero.
"""

import csv
import json
from collections import defaultdict
from functools import lru_cache

import numpy as np

from . import areas, car, coordinates, geodata, members, municipal
from . import territory_sources as src
from .integrity import require

RADII = (1, 5, 10, 25, 50)
YEARS = list(range(2017, 2026))
JOIN_KM = 1.0
DRAW_KM = 25
MAX_FIRES = 200
WFS_VERSION = "1.0.0"
LAT0, ROWS = -35.0, int(42 / geodata.DLAT)


def site_key(lon, lat):
    return f"{lon:.4f}_{lat:.4f}"


def bbox(lon, lat, km):
    dx, dy = km / (111.32 * np.cos(np.radians(lat))), km / 110.57
    return lon - dx, lat - dy, lon + dx, lat + dy


def distance(lon, lat, x, y):
    return np.hypot((x - lon) * np.cos(np.radians(lat)) * 111.32, (y - lat) * 110.57)


def disk(lon, lat, km, n=90):
    t = np.linspace(0, 2 * np.pi, n + 1)
    ring = np.column_stack(
        [lon + km / (111.32 * np.cos(np.radians(lat))) * np.cos(t), lat + km / 110.57 * np.sin(t)]
    )
    ring[-1] = ring[0]
    return [ring.tolist()]


def cover(shapes):
    return geodata.union(*geodata.intervals(shapes, LAT0, ROWS))


def audit_blocks(edition):
    """Blocos analisados no acervo inteiro, com auditoria e ano."""
    pointer = edition / "corpus/LATEST"
    require(pointer.is_file(), "rode pipeline.py --corpus antes do painel")
    with (edition / "corpus" / pointer.read_text(encoding="utf-8").strip() / "identity.csv").open(
        encoding="utf-8-sig", newline=""
    ) as f:
        return {r["block_id"]: r for r in csv.DictReader(f) if not r["excluded"]}


def points_in_reports(source, edition, identity, town):
    """Coordenadas de cada bloco. `town(lon, lat)` dá o nome normalizado do município do ponto.

    Pares separados por outras colunas só valem se o relatório escreve o município onde caem.
    """
    with (edition / "full_review/versions.csv").open(encoding="utf-8-sig", newline="") as f:
        spans = {r["block_id"]: (int(r["start"]), int(r["end"])) for r in csv.DictReader(f)}
    pages = {}
    with (source / "pages.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            pages[r["document_id"], r["page_number"]] = r["text"]
    plain = defaultdict(str)
    for (document, _), text in pages.items():
        plain[document] += municipal.key(text, "")[0]
    found = defaultdict(set)
    # PDF com uma só auditoria: anexos fora do trecho dos critérios também são dela
    single = defaultdict(set)
    for r in identity.values():
        single[r["document"]].add((r["holder"], r["year"], r["days"], r["version"]))
    last_page = defaultdict(int)
    for document, page in pages:
        last_page[document] = max(last_page[document], page)
    for block, r in identity.items():
        first, last = spans[block]
        if len(single[r["document"]]) == 1:
            first, last = 1, last_page[r["document"]]
        for page in range(first, last + 1):
            text = pages.get((r["document"], page), "")
            near = {(x, y) for x, y, _, _ in coordinates.parse(text, municipal.BRAZIL)}
            for x, y, _, _ in coordinates.parse(text, municipal.BRAZIL, loose=True):
                name = None if (x, y) in near else town(x, y)
                if (x, y) in near or (name and name in plain[r["document"]]):
                    found[round(x, 4), round(y, 4)].add(block)
    return found


def cluster(points):
    sites = []
    for (x, y), blocks in sorted(points.items(), key=lambda p: (-len(p[1]), p[0])):
        for s in sites:
            if distance(s["lon"], s["lat"], x, y) <= JOIN_KM:
                s["blocks"] |= blocks
                break
        else:
            sites.append(dict(lon=x, lat=y, blocks=set(blocks)))
    return sorted(sites, key=lambda s: (s["lon"], s["lat"]))


def features(doc):
    out = []
    for f in doc["features"]:
        year = f["properties"]["year"]
        for rings in geodata.polygons(f["geometry"]):
            outer = np.asarray(rings[0], dtype=float)
            out.append((year, rings, (*outer.min(0), *outer.max(0)), f.get("id")))
    return out


def current(doc):
    """Recortes gravados por consultas antigas vinham vazios e não valem."""
    return doc.get("wfs") == WFS_VERSION


def overlaps(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def contains(outer, inner):
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def prodes_sources(cache):
    pilot = []
    for layer in src.LAYERS:
        path = cache / (layer.split(":")[0] + ".geojson")
        if path.is_file():
            pilot += features(json.loads(path.read_bytes()))
    return pilot


def rings_prodes(site, polys, covered):
    """Hectares por raio e ano; nulo quando o recorte baixado não cobre o círculo."""
    out = {}
    for km in RADII:
        if not covered or not contains(covered, bbox(site["lon"], site["lat"], km)):
            out[km] = None
            continue
        area = cover([disk(site["lon"], site["lat"], km)])
        near = [p for p in polys if overlaps(p[2], bbox(site["lon"], site["lat"], km))]
        row = []
        for y in YEARS:
            shapes = [p[1] for p in near if p[0] == y]
            row.append(
                round(geodata.hectares(geodata.intersect(cover(shapes), area), LAT0), 1) if shapes else 0.0
            )
        out[km] = row
    return out


def mesh(cache):
    """Malha municipal simplificada para desenho, se já baixada."""
    path = cache / "national/br_municipios.geojson"
    if not path.is_file():
        return None
    out = {}
    for f in json.loads(path.read_bytes())["features"]:
        parts = []
        for rings in geodata.polygons(f["geometry"]):
            ring = rings[0]
            if len(ring) < 4:
                continue
            simple = geodata.simplify(ring, 0.02)
            if len(simple) >= 4:
                parts.append("M" + "L".join(f"{x:.2f} {-y:.2f}" for x, y in simple) + "Z")
        out[str(f["properties"]["codarea"])] = "".join(parts)
    return out


def ndvi_table(cache):
    path = cache / "national/ndvi.csv"
    out = defaultdict(list)
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                out[r["site"]].append(
                    [int(r["year"]), r["season"], r["date"], float(r["ndvi"]), float(r["valid_pct"])]
                )
    return out


def locations(dest, edition, source):
    """Locais com município; usado também pelo download."""
    cache = dest / "territory_sources"
    identity = audit_blocks(edition)
    cities = municipal.landcover(cache)
    _, totals, names, detections = municipal.fires(cache)

    @lru_cache(maxsize=None)
    def town(lon, lat):
        i, km = municipal.locate(lon, lat, detections)
        return None if km > municipal.FAR_KM else names[i][0]

    found = points_in_reports(source, edition, identity, town)
    by_name = {municipal.key(c["name"], c["uf"]): code for code, c in cities.items()}
    sites, discarded = [], 0
    for s in cluster(found):
        i, km = municipal.locate(s["lon"], s["lat"], detections)
        code = by_name.get(names[i])
        if km > municipal.FAR_KM or code is None:
            discarded += 1
            continue
        rows = [identity[b] for b in s.pop("blocks")]
        audits = {(r["holder"], r["year"], r["days"] or r["document"], r["version"]) for r in rows}
        s["keys"] = audits
        s.update(
            id=f"L{len(sites) + 1:03d}",
            key=site_key(s["lon"], s["lat"]),
            code=code,
            mun=cities[code]["name"],
            uf=cities[code]["uf"],
            audits=len(audits),
            years=sorted({int(r["year"]) for r in rows if r["year"]}),
            holders=sorted({r["name"] for r in rows}),
        )
        sites.append(s)
    return sites, discarded, detections, totals


def certified_area(edition, places):
    """Soja declarada nas auditorias de cada ano, repartida pelos municípios citados."""
    stamp = (edition / "corpus/LATEST").read_text(encoding="utf-8").strip()
    path = edition / "corpus" / stamp / "areas.csv"
    require(path.is_file(), "rode pipeline.py --corpus de novo: falta areas.csv")
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    with (path.parent / "identity.csv").open(encoding="utf-8-sig", newline="") as f:
        holders = {r["holder"] for r in csv.DictReader(f) if not r["excluded"]}
    return dict(
        holders=len(holders),
        holders_with_area=len({r["holder"] for r in rows}),
        years=areas.territory(rows, places),
    )


def parcel(cache, site, polys, covered, fires):
    """Imóvel do CAR no local, com o que o satélite registrou dentro dele."""
    path = car.path_for(cache / "national", site["key"])
    if not path.is_file():
        return None
    match, count = car.choose(json.loads(path.read_bytes()), site["lon"], site["lat"])
    if match is None:
        return None
    props, shapes = match
    box, area = car.bounds(shapes), cover(shapes)
    prodes = None
    if covered and contains(covered, box):
        prodes = {}
        for y in YEARS:
            found = [p[1] for p in polys if p[0] == y and overlaps(p[2], box)]
            if found:
                prodes[y] = round(geodata.hectares(geodata.intersect(cover(found), area), LAT0), 1)
    lon, lat, year = fires
    near = (lon >= box[0]) & (lon <= box[2]) & (lat >= box[1]) & (lat <= box[3]) & (year >= YEARS[0] - 1)
    ix = np.flatnonzero(near)
    ix = ix[car.inside(lon[ix], lat[ix], shapes)]
    pad = max(box[2] - box[0], box[3] - box[1]) * 0.12 + 0.004
    view = (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)
    cleared = [
        [p[0], [[round(x, 4), round(y, 4)] for x, y in geodata.simplify(p[1][0], 0.0004)]]
        for p in polys
        if p[0] in YEARS and overlaps(p[2], view)
    ]
    return dict(
        cleared=cleared,
        code=props.get("cod_imovel", ""),
        status=props.get("status_imovel", ""),
        created=str(props.get("dat_criacao") or "")[:10],
        declared_ha=props.get("area"),
        mapped_ha=round(geodata.hectares(area, LAT0), 1),
        matches=count,
        box=[round(v, 4) for v in box],
        rings=[geodata.simplify(r, 0.0002) for rings in shapes for r in rings],
        prodes=prodes,
        fires={int(y): int((year[ix] == y).sum()) for y in set(year[ix].tolist())},
        points=[[round(float(lon[i]), 4), round(float(lat[i]), 4), int(year[i])] for i in ix[:600]],
    )


def confrontation(edition, source, keys, parcels):
    """Auditorias sem coordenada própria usam as fazendas do mesmo certificado, com essa marca."""
    audits, verdicts, holders = car.corpus_verdicts(edition, source)
    sites_of, holder_sites = defaultdict(set), defaultdict(set)
    for site, units in keys.items():
        for holder, year, when, version in units:
            sites_of[car.unit_id(holder, year, when, version)].add(site)
            holder_sites[holder].add(site)
    borrowed = {u for u in audits if u not in sites_of and holders[u][0] in holder_sites}
    for unit in borrowed:
        sites_of[unit] = holder_sites[holders[unit][0]]
    rows = car.confront(audits, verdicts, sites_of, parcels, borrowed)
    for r in rows:
        r["certificate"], r["group"] = holders[r["unit"]]
    return rows


def build(dest, edition, source):
    cache = dest / "territory_sources"
    sites, discarded, (lon, lat, _), totals = locations(dest, edition, source)
    year = np.repeat(np.array(municipal.FIRE_YEARS), [totals[y] for y in municipal.FIRE_YEARS])
    require(len(year) == len(lon), "focos sem ano")
    pilot = prodes_sources(cache)
    ndvi = ndvi_table(cache)
    drawn, polygons = set(), []
    places = defaultdict(lambda: defaultdict(int))
    for s in sites:
        for holder in {k[0] for k in s["keys"]}:
            places[holder][s["uf"], s["code"]] += 1
    certified = certified_area(edition, places)
    cited = defaultdict(lambda: [set(), 0])
    keys, parcels = {s["id"]: s["keys"] for s in sites}, {}
    for s in sites:
        cited[s["code"]][0].update(s.pop("keys"))
        cited[s["code"]][1] += 1
    for s in sites:
        print(f"Local {s['id']} de {len(sites)} · {s['mun']}/{s['uf']}", flush=True)
        box = bbox(s["lon"], s["lat"], max(RADII))
        near = (lon >= box[0]) & (lon <= box[2]) & (lat >= box[1]) & (lat <= box[3]) & (year >= YEARS[0])
        x, y, t = lon[near].astype(float), lat[near].astype(float), year[near]
        d = distance(s["lon"], s["lat"], x, y)
        s["fires"] = {km: [int(((d <= km) & (t == a)).sum()) for a in YEARS] for km in RADII}
        s["points"] = []
        for a in YEARS:
            ix = np.flatnonzero((d <= DRAW_KM) & (t == a))
            ix = ix[:: max(1, int(np.ceil(len(ix) / MAX_FIRES)))]
            s["points"].append([[round(float(x[i]), 3), round(float(y[i]), 3)] for i in ix])

        own = cache / "national" / f"prodes_{s['key']}.geojson"
        doc = json.loads(own.read_bytes()) if own.is_file() else {}
        if current(doc):
            polys, covered = features(doc), doc["bbox_requested"]
        else:
            polys, covered = pilot, src.BOX if pilot else None
        s["prodes"] = rings_prodes(s, polys, covered)
        found = parcel(cache, s, polys, covered, (lon, lat, year))
        if found:
            parcels[s["id"]] = found
        view = bbox(s["lon"], s["lat"], DRAW_KM)
        for p in polys:
            if p[0] in YEARS and overlaps(p[2], view) and max(p[2][2] - p[2][0], p[2][3] - p[2][1]) > 0.003:
                mark = (p[0], tuple(round(float(v), 4) for v in p[2]))
                if mark not in drawn:
                    drawn.add(mark)
                    polygons.append(
                        [p[0], [round(float(v), 3) for v in p[2]], geodata.simplify(p[1][0], 0.001)]
                    )
        s["ndvi"] = ndvi.get(s.pop("key"), None)
    towns = {municipal.key(c["name"], c["uf"])[0] for c in municipal.landcover(cache).values()}
    listed, coverage, branches = members.build(
        edition, source, audit_blocks(edition), sites, parcels, distance, JOIN_KM, towns
    )
    return dict(
        members=listed,
        coverage=coverage,
        branches=branches,
        cited={code: [len(audits), n] for code, (audits, n) in cited.items()},
        audits_located=len(set().union(*(a for a, _ in cited.values()))) if cited else 0,
        radii=list(RADII),
        years=YEARS,
        sites=sites,
        certified=certified,
        parcels=parcels,
        confront=confrontation(edition, source, keys, parcels),
        rules=car.RULES,
        car_queried=sum(car.path_for(cache / "national", site_key(s["lon"], s["lat"])).is_file() for s in sites),
        polygons=polygons,
        mesh=mesh(cache),
        discarded=discarded,
    )
