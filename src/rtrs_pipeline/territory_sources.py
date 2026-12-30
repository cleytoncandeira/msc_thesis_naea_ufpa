"""Public snapshots for the fixed Sorriso / Nova Mutum pilot. No private query parameters."""

import csv
import io
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET

from .integrity import digest, require

PLACES = {"5107925": "Sorriso", "5106224": "Nova Mutum"}
BOX = (-57.3, -14.9, -54.5, -11.1)
LAYERS = [
    "prodes-amazon-nb:yearly_deforestation_biome",
    "prodes-cerrado-nb:yearly_deforestation",
]
URLS = {
    "soja.json": "https://apisidra.ibge.gov.br/values/t/5457/n6/5107925,5106224/v/214,216,112,8331/p/2000-2024/c782/40124",
    "cover.zip": "https://drive.usercontent.google.com/download?id=1otOqymHuixvkRGVl65zTTNyfaHo46Gqk&export=download&confirm=t",
    **{
        code
        + ".json": f"https://servicodados.ibge.gov.br/api/v3/malhas/municipios/{code}?formato=application/vnd.geo%2Bjson&qualidade=maxima&periodo=2022"
        for code in PLACES
    },
    **{
        str(y)
        + ".zip": f"https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/anual/Brasil_sat_ref/focos_br_ref_{y}.zip"
        for y in range(2003, 2026)
    },
    **{
        layer.split(":")[0]
        + ".geojson": f"https://terrabrasilis.dpi.inpe.br/geoserver/ows?service=WFS&version=1.0.0&request=GetFeature&typeName={layer}&outputFormat=application/json&CQL_FILTER=BBOX(geom,-57.3,-14.9,-54.5,-11.1)%20AND%20year%20BETWEEN%202017%20AND%202025"
        for layer in LAYERS
    },
}


def snapshot(cache):
    import requests

    cache.mkdir(parents=True, exist_ok=True)
    records = {}
    for i, (name, url) in enumerate(URLS.items(), 1):
        p = cache / name
        if not p.exists():
            print(f"Base pública {i}/{len(URLS)} · {name}", flush=True)
            with NamedTemporaryFile(dir=cache, delete=False) as f:
                tmp = Path(f.name)
            try:
                with (
                    requests.get(url, stream=True, timeout=(20, 180)) as r,
                    tmp.open("wb") as f,
                ):
                    r.raise_for_status()
                    for b in r.iter_content(262144):
                        f.write(b)
                if name.endswith(".zip"):
                    require(zipfile.is_zipfile(tmp), f"ZIP inválido · {name}")
                else:
                    doc = json.loads(tmp.read_bytes())
                    if name.endswith(".geojson"):
                        check_layer(doc)
                tmp.replace(p)
            finally:
                tmp.unlink(missing_ok=True)
        records[name] = {"url": url, "sha256": digest(p), "bytes": p.stat().st_size}
    return records


def check_layer(doc):
    require(
        doc["numberMatched"] == len(doc["features"]) > 0
        and doc["crs"]["properties"]["name"].endswith("4674"),
        "PRODES incompleto ou projeção alterada",
    )


def boundaries(cache):
    from shapely.geometry import shape

    out = {}
    for k in PLACES:
        (x,) = json.loads((cache / (k + ".json")).read_bytes())["features"]
        require(x["properties"]["codarea"] == k, "código IBGE inesperado")
        out[k] = shape(x["geometry"])
        require(out[k].is_valid, "malha inválida")
    return out


def pam(data):
    fields = {
        "214": "tonnes",
        "216": "harvest_ha",
        "112": "kg_ha",
        "8331": "planted_ha",
    }
    out = defaultdict(dict)
    for x in data[1:]:
        year = int(x["D3C"])
        code = x["D1C"]
        key = fields[x["D2C"]]
        require(
            code in PLACES
            and x["D4C"] == "40124"
            and "Soja" in x["D4N"]
            and x["D1N"] == PLACES[code] + " (MT)"
            and 2000 <= year <= 2024
            and key not in out[code, year],
            "PAM inconsistente",
        )
        out[code, year][key] = int(x["V"]) if x["V"].isdigit() else None
    require(len(out) == 50 and all(len(d) == 4 for d in out.values()), "PAM incompleta")
    return out


def workbook_rows(sheet, shared):
    # Restrict XML parsing to the target geocodes. Input is the published Excel layout.
    needle = re.compile(
        rb'<c r="F\d+"[^>]*><v>(?:'
        + b"|".join(str(shared.index(k)).encode() for k in PLACES)
        + rb")</v>"
    )
    tail = b""
    while chunk := sheet.read(524288):
        *rows, tail = (tail + chunk).split(b"</row>")
        for part in rows:
            if not needle.search(part) and b'<row r="1"' not in part:
                continue
            row = ET.fromstring(part[part.index(b"<row ") :] + b"</row>")
            result = {}
            for cell in row:
                value = cell.findtext("v")
                if value is None:
                    continue
                result[cell.attrib["r"].rstrip("0123456789")] = (
                    shared[int(value)] if cell.get("t") == "s" else value
                )
            yield result


def landcover(cache):
    with zipfile.ZipFile(cache / "cover.zip") as z:
        (name,) = [n for n in z.namelist() if n.endswith(".xlsx")]
        book = io.BytesIO(z.read(name))
    out = defaultdict(Counter)
    seen = set()
    with zipfile.ZipFile(book) as z:
        shared = [
            "".join(x.itertext()) for x in ET.fromstring(z.read("xl/sharedStrings.xml"))
        ]
        with z.open("xl/worksheets/sheet2.xml") as sheet:
            rows = workbook_rows(sheet, shared)
            header = next(rows)
            require(
                header["F"] == "geocode" and header["I"] == "class",
                "estrutura MapBiomas alterada",
            )
            cols = {
                c: int(t[1:])
                for c, t in header.items()
                if re.fullmatch("y20[0-2][0-9]", t)
            }
            require(
                set(cols.values()) == set(range(2000, 2026)),
                "períodos MapBiomas divergentes",
            )
            for row in rows:
                k = row["F"]
                key = k, row["C"], row["I"]
                require(
                    key not in seen and PLACES[k] == row["G"],
                    "classe ou município duplicado",
                )
                seen.add(key)
                for col, y in cols.items():
                    a = float(row[col])
                    r = out[k, y]
                    r["mapped_ha"] += a
                    if row["K"].startswith(("1. ", "2. ")):
                        r["native_ha"] += a
                    if row["I"] == "33":
                        r["water_ha"] += a
                    if row["I"] == "39":
                        r["soy_map_ha"] += a
    require(
        len(out) == 52
        and all(r["mapped_ha"] > 0 and r["native_ha"] > 0 for r in out.values()),
        "cobertura incompleta",
    )
    return out


def fires(cache, start=2003):
    for y in range(start, 2026):
        with zipfile.ZipFile(cache / f"{y}.zip") as z:
            (name,) = [n for n in z.namelist() if n.endswith(".csv")]
            with z.open(name) as f:
                reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig"))
                require(
                    next(reader)[1:5] == ["foco_id", "lat", "lon", "data_pas"],
                    "colunas INPE alteradas",
                )
                points = []
                ids = set()
                for row in reader:
                    if not row:
                        continue
                    lat = float(row[2])
                    if not BOX[1] <= lat <= BOX[3]:
                        continue
                    lon = float(row[3])
                    if not BOX[0] <= lon <= BOX[2]:
                        continue
                    require(
                        row[4].strip()[:4] == str(y) and row[1].strip() not in ids,
                        "data ou duplicata INPE",
                    )
                    ids.add(row[1].strip())
                    points.append((lon, lat))
                require(bool(points), "ano de focos vazio")
                yield y, points
