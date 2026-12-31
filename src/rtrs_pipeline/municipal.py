"""Camada de todos os municípios: MapBiomas, focos INPE e coordenadas das auditorias.

Sem malha nacional: a posição do município é a mediana dos focos nele detectados, e
o município de uma coordenada é o da maioria das detecções mais próximas.
"""

import csv
import io
import json
import re
import unicodedata
import zipfile
from array import array
from collections import Counter, defaultdict
from functools import lru_cache
from xml.etree import ElementTree as ET

import numpy as np

from .coordinates import parse
from .geodata import UF
from .integrity import latest, require

BRAZIL = (-74.0, -33.8, -34.7, 5.3)
COVER_YEARS = list(range(2000, 2026))
FIRE_YEARS = list(range(2003, 2026))
NEIGHBOURS = 9
FAR_KM = 30
CELL = re.compile(rb'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|><v>([^<]*)</v></c>)')


def key(name, uf):
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.lower()), uf


@lru_cache(maxsize=1)
def landcover(cache):
    """Hectares de soja mapeada, formações nativas e total por município e ano."""
    with zipfile.ZipFile(cache / "cover.zip") as z:
        (name,) = [n for n in z.namelist() if n.endswith(".xlsx")]
        book = io.BytesIO(z.read(name))
    cities, seen = {}, {}
    with zipfile.ZipFile(book) as z:
        shared = ["".join(x.itertext()) for x in ET.fromstring(z.read("xl/sharedStrings.xml"))]

        def rows(sheet):
            tail = b""
            while chunk := sheet.read(1 << 20):
                *parts, tail = (tail + chunk).split(b"</row>")
                for part in parts:
                    yield {
                        c.decode(): shared[int(v)] if b't="s"' in attrs else v.decode()
                        for c, attrs, v in CELL.findall(part)
                        if v
                    }

        with z.open("xl/worksheets/sheet2.xml") as sheet:
            lines = rows(sheet)
            header = next(lines)
            require(header["F"] == "geocode" and header["I"] == "class", "estrutura MapBiomas alterada")
            cols = {c: int(t[1:]) for c, t in header.items() if re.fullmatch("y20[0-2][0-9]", t)}
            require(sorted(cols.values()) == COVER_YEARS, "períodos MapBiomas divergentes")
            for row in lines:
                code = row.get("F", "")
                # Lagoas (43000xx) não são municípios; há também uma linha sem valores.
                if not re.fullmatch(r"\d{7}", code) or code in ("4300001", "4300002"):
                    continue
                if not any(float(row.get(c) or 0) for c in cols):
                    continue
                state = row["E"].upper()
                require(state in UF, "estado desconhecido · " + state)
                city = cities.setdefault(
                    code,
                    dict(
                        code=code,
                        name=row["G"],
                        uf=UF[state],
                        soy=np.zeros(len(cols)),
                        native=np.zeros(len(cols)),
                        total=np.zeros(len(cols)),
                    ),
                )
                values = np.array([float(row.get(c) or 0) for c in cols])
                # Há frações de uma mesma classe em linhas separadas: somam. Cópia exata, não.
                parts = seen.setdefault((code, row["C"], row["I"]), [])
                require(not any(np.array_equal(values, v) for v in parts), "linha repetida no MapBiomas")
                parts.append(values)
                city["total"] += values
                if row["K"].startswith(("1. ", "2. ")):
                    city["native"] += values
                if row["I"] == "39":
                    city["soy"] += values
    return cities


@lru_cache(maxsize=1)
def fires(cache):
    """Focos por município e ano, com as coordenadas de todas as detecções."""
    index, names = {}, []
    lon, lat, who = array("f"), array("f"), array("i")
    counts = defaultdict(Counter)
    totals = {}
    for year in FIRE_YEARS:
        with zipfile.ZipFile(cache / f"{year}.zip") as z:
            (name,) = [n for n in z.namelist() if n.endswith(".csv")]
            with z.open(name) as f:
                reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig"))
                header = next(reader)
                state, city = header.index("estado"), header.index("municipio")
                n = 0
                for row in reader:
                    if not row or row[state] not in UF:
                        continue
                    k = key(row[city], UF[row[state]])
                    i = index.get(k)
                    if i is None:
                        i = index[k] = len(names)
                        names.append(k)
                    lat.append(float(row[2]))
                    lon.append(float(row[3]))
                    who.append(i)
                    counts[k][year] += 1
                    n += 1
        totals[year] = n
        print(f"Focos nacionais {year} · {n}", flush=True)
    arrays = [np.frombuffer(a, dtype=t) for a, t in ((lon, np.float32), (lat, np.float32), (who, np.int32))]
    return counts, totals, names, arrays


def locate(lon, lat, detections):
    """Município da maioria das detecções mais próximas e a distância da primeira."""
    x, y, who = detections
    squeeze = np.float32(np.cos(np.radians(lat)))

    def nearest(ix):
        d = ((x[ix] - lon) * squeeze) ** 2 + (y[ix] - lat) ** 2
        order = np.argpartition(d, NEIGHBOURS)[:NEIGHBOURS]
        order = order[np.argsort(d[order])]
        return ix[order], d[order]

    # quase sempre os vizinhos estão a menos de meio grau: evita medir o país inteiro
    ix = np.flatnonzero((np.abs(y - lat) < 0.5) & (np.abs(x - lon) < 0.5))
    near = d = None
    if len(ix) > NEIGHBOURS:
        near, d = nearest(ix)
    if near is None or d[-1] > (0.5 * squeeze) ** 2:
        near, d = nearest(np.arange(len(x)))
    best = Counter(who[near].tolist()).most_common(1)[0][0]
    return best, float(np.sqrt(d[0])) * 111.2


def audit_points(source, edition):
    """Coordenadas no Brasil citadas nas páginas de cada bloco de auditoria."""
    folder = edition / "full_review"
    with (folder / "versions.csv").open(encoding="utf-8-sig", newline="") as f:
        blocks = {r["block_id"]: r for r in csv.DictReader(f)}
    with (folder / "unit_map.csv").open(encoding="utf-8-sig", newline="") as f:
        units = {r["block_id"]: r["unit"] for r in csv.DictReader(f) if r["unit"]}
    pages = {}
    with (source / "pages.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            pages[r["document_id"], r["page_number"]] = r["text"]
    found = defaultdict(set)
    for block, unit in units.items():
        v = blocks[block]
        document = block.split("#")[0]
        for page in range(int(v["start"]), int(v["end"]) + 1):
            for x, y, _, _ in parse(pages.get((document, page), ""), BRAZIL):
                found[round(x, 4), round(y, 4)].add(unit)
    return found, len(set(units.values()))


def comparison(checks):
    """Piloto pelo nome do município (INPE) contra a contagem pela malha IBGE."""
    out = {}
    for difference, field, *_ in checks:
        out[field] = max(out.get(field, 0), difference)
    return {f"pilot_max_diff_{k}": round(float(v), 2) for k, v in out.items()}


def build(dest, edition, source):
    cache = dest / "territory_sources"
    previous, manifest = latest(edition / "territory")
    old = json.loads((previous / "geo.json").read_bytes())
    print("MapBiomas de todos os municípios...", flush=True)
    cities = landcover(cache)
    counts, totals, names, detections = fires(cache)

    order = np.argsort(detections[2], kind="stable")
    cuts = np.searchsorted(detections[2][order], np.arange(len(names) + 1))
    position = {
        k: [round(float(np.median(detections[a][order[cuts[i] : cuts[i + 1]]])), 3) for a in (0, 1)]
        for i, k in enumerate(names)
    }
    by_name = {key(c["name"], c["uf"]): code for code, c in cities.items()}
    require(len(by_name) == len(cities), "municípios homônimos no mesmo estado")

    found, unit_total = audit_points(source, edition)
    cited, points, far = defaultdict(set), Counter(), 0
    for (x, y), units in sorted(found.items()):
        i, km = locate(x, y, detections)
        code = by_name.get(names[i])
        if km > FAR_KM or code is None:
            far += 1
            continue
        cited[code] |= units
        points[code] += 1

    # Controle do método: pontos do piloto têm município conhecido pela malha do IBGE.
    pilot = [by_name.get(names[locate(p["lon"], p["lat"], detections)[0]]) == p["code"] for p in old["points"]]

    checks = []
    for row in old["annual"]:
        city, i = cities[row["code"]], COVER_YEARS.index(row["year"])
        pairs = [("soy_map_ha", round(float(city["soy"][i]), 2)), ("native_ha", round(float(city["native"][i]), 2))]
        if row["fires"] is not None:
            pairs.append(("fires", counts[key(city["name"], city["uf"])][row["year"]]))
        for field, new in pairs:
            checks.append((abs(new - row[field]), field, row["code"], row["year"], row[field], new))

    worst = comparison(checks)
    require(
        max(worst["pilot_max_diff_soy_map_ha"], worst["pilot_max_diff_native_ha"]) <= 0.01
        and worst["pilot_max_diff_fires"] <= 10,
        "camada nacional diverge do piloto",
    )
    rows, unplaced = [], []
    for code, c in sorted(cities.items()):
        k = key(c["name"], c["uf"])
        if k not in position:
            unplaced.append(f"{c['name']}/{c['uf']}")
        rows.append(
            [
                code,
                c["name"],
                c["uf"],
                position.get(k),
                [round(float(v)) for v in c["soy"]],
                [round(float(v)) for v in c["native"]],
                round(float(c["total"][-1])),
                [counts[k][y] if k in counts else 0 for y in FIRE_YEARS],
                len(cited.get(code, ())),
                points[code],
            ]
        )
    matched = sum(sum(counts[k].values()) for k in counts if k in by_name)
    quality = {
        "municipalities": len(rows),
        "without_position": len(unplaced),
        "fires_total": sum(totals.values()),
        "fires_matched_pct": round(100 * matched / sum(totals.values()), 3),
        "audit_units": unit_total,
        "units_with_coordinates": len({u for s in found.values() for u in s}),
        "units_located": len({u for s in cited.values() for u in s}),
        "coordinates": len(found),
        "coordinates_discarded": far,
        "municipalities_cited": len(cited),
        "pilot_points_ok": sum(pilot),
        "pilot_points": len(pilot),
        **comparison(checks),
    }
    return {
        "cover_years": COVER_YEARS,
        "fire_years": FIRE_YEARS,
        "rows": rows,
        "quality": quality,
    }
