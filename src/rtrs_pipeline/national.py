"""National point inventory. No external query contains a report identifier or location."""

import csv
import io
import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import fitz
import numpy as np
import pyogrio
import rasterio
import requests
import shapely as sh
from pyproj import Geod

from .chronology_io import obtain
from .page_verify import locate
from .parcel_history import named, norm
from .storage import read, write
from .synthesis import digest, require
from .territory_sources import URLS

MESH = "https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/malhas_municipais/municipio_2024/Brasil/BR_Municipios_2024.zip"
RAIN = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/monthly/global/tifs/"
UF = dict(
    zip(
        [
            "11",
            "12",
            "13",
            "14",
            "15",
            "16",
            "17",
            "21",
            "22",
            "23",
            "24",
            "25",
            "26",
            "27",
            "28",
            "29",
            "31",
            "32",
            "33",
            "35",
            "41",
            "42",
            "43",
            "50",
            "51",
            "52",
            "53",
        ],
        [
            "RO",
            "AC",
            "AM",
            "RR",
            "PA",
            "AP",
            "TO",
            "MA",
            "PI",
            "CE",
            "RN",
            "PB",
            "PE",
            "AL",
            "SE",
            "BA",
            "MG",
            "ES",
            "RJ",
            "SP",
            "PR",
            "SC",
            "RS",
            "MS",
            "MT",
            "GO",
            "DF",
        ],
        strict=True,
    )
)
CAR = re.compile(
    r"(?<!\w)([A-Z]{2})\s*[-–]\s*(\d{7})\s*[-–]\s*((?:[0-9A-F][.\s]*){31}[0-9A-F])(?![0-9A-F])",
    re.IGNORECASE,
)
AX = r"""(\d{1,3})\s*[°º]\s*(\d{1,2})\s*['’′‘´”]\s*(\d{1,2}(?:[.,]\s*\d(?:\s?\d){0,4})?)\s*["”″'’‘“´](?:\s?['’‘´])?\s*([NSWOE])?"""
PAIR = re.compile(
    r"(?<!\d)"
    + AX
    + r"\s*(?:(?:-\s*\d{1,2}[.,]\d{4,8}\s+Long\.|[;,]\s*Long\.|[/,;]|e\b|longitude:?|latitude:?)\s*)?"
    + AX,
    re.IGNORECASE,
)


DEC = re.compile(
    r"(?<![\dA-Za-z])(-\s*\d{1,2}[.,]\d{4,18})\s*(?:(?:,|;|/|e|Lat\.?|Long\.?|longitude:?)\s*)?(-\s*\d{1,2}[.,]\d{4,18})(?!\d)",
    re.IGNORECASE,
)
DM = re.compile(
    r"""(\d{1,2})[°º]\s*(\d{1,2}[.,]\d{2,6})['’′]\s*S\s*(?:Longitude:?\s*)?(\d{2})[°º]\s*(\d{1,2}[.,]\d{2,6})['’′]\s*[WO]""",
    re.IGNORECASE,
)
DEG = re.compile(
    r"(?<![\d.])(-?\s*\d{1,2}[.,]\d{4,7}(?:\s\d)?)\s*[°º]\s*[,;]?\s*(-?\s*\d{1,2}[.,]\d{4,7}(?:\s\d)?)\s*[°º]"
)


PREFIX = re.compile(
    r"""\b[WO]\s*(\d\d)[°º]\s*(\d{1,2})['’]\s*(\d{1,2}(?:[.,]\d+)?)["”]\s*,?\s*S\s*(\d{1,2})[°º]\s*(\d{1,2})['’]\s*(\d{1,2}(?:[.,]\d+)?)["”]""",
    re.IGNORECASE,
)
LABEL = re.compile(
    r"\bS:\s*-\s*(\d{1,2}[.,]\d{4,}(?:\s\d+)?)\s+W:\s*-\s*(\d\d[.,]\d{4,}(?:\s\d{3,})?)",
    re.IGNORECASE,
)
SOUTH = re.compile(
    r"/(?:MT|MS|GO|PR|MG|SP|RS)\s+(\d{1,2}[.,]\d{5,8})\s+-(\d\d[.,]\d{5,8})\b"
)


NOSPACE = re.compile(r"(?<!\d)-(\d\d)(\d{12,16})\s+-(\d\d)(\d{12,16})(?!\d)")
SPLIT = re.compile(
    r"-(\d{1,2}\.\d{3,4})\s+(\d{2,6})\s+-(\d{2}\.\d{3,4})\s+(\d{2,6})(?!\d)"
)
LATFIRST = re.compile(
    r"""\bS\s*(\d{1,2})[oº°]\s*(\d{1,2})['’]\s*(\d{1,2})(?:’’|''|")\s+W\s*(\d{2})[oº°]\s*(\d{1,2})['’]\s*(\d{1,2})(?:’’|''|")""",
    re.IGNORECASE,
)
SHORT = re.compile(
    r"(?<!\d)-(\d{1,2}[.,]\d{2,5})\s*[,;]?\s*-(\d{1,2}[.,]\d{2,5})(?!\d)"
)


def coords(text):
    for pat in (
        PAIR,
        DEC,
        DEG,
        DM,
        PREFIX,
        LABEL,
        SOUTH,
        NOSPACE,
        SPLIT,
        LATFIRST,
        SHORT,
    ):
        for m in pat.finditer(text):
            issue = ""
            if pat is SHORT:
                if m.start() > 0 and text[m.start() - 1].isalnum():
                    continue
                if not re.search(
                    r"latitude|coordenada", text, re.IGNORECASE
                ) or DEC.fullmatch(m[0]):
                    continue
                lon, lat = sorted(-float(x.replace(",", ".")) for x in m.groups())
                method = "decimal curto"
            elif pat is LATFIRST:
                a, b, c, d, e, f = map(int, m.groups())
                lat, lon = -a - b / 60 - c / 3600, -d - e / 60 - f / 3600
                method = "DMS sul-oeste"
                if max(b, c, e, f) >= 60:
                    issue = "ângulo inválido"
            elif pat is SPLIT:
                if not re.search("Lat Long", text, re.IGNORECASE):
                    continue
                lat, lon = -float(m[1] + m[2]), -float(m[3] + m[4])
                method = "decimal repartido"
            elif pat is NOSPACE:
                if "COORDENADAS" not in text.upper():
                    continue
                lon, lat = -float(m[1] + "." + m[2]), -float(m[3] + "." + m[4])
                method = "decimal inferido"
            elif pat is PREFIX:
                a, b, c, d, e, f = (float(x.replace(",", ".")) for x in m.groups())
                lon, lat = -a - b / 60 - c / 3600, -d - e / 60 - f / 3600
                method = "DMS prefixado"
                if max(b, c, e, f) >= 60:
                    issue = "ângulo inválido"
            elif pat is LABEL or pat is SOUTH:
                lat, lon = (
                    -float(x.replace(",", ".").replace(" ", "")) for x in m.groups()
                )
                method = "decimal rotulado" if pat is LABEL else "decimal inferido"
            elif pat is DM:
                a, b, c, d = (float(x.replace(",", ".")) for x in m.groups())
                lat, lon = -a - b / 60, -c - d / 60
                method = "minutos decimais"
                if max(b, d) >= 60:
                    issue = "ângulo inválido"
            elif pat is DEG:
                lat, lon = (
                    float(x.replace(" ", "").replace(",", ".")) for x in m.groups()
                )
                method = "decimal com grau"
                if lat > 0 and lon > 0 and "latitude" in text.lower():
                    lat, lon = -lat, -lon
                    method = "decimal inferido"
                elif lat < 0 and lon < 0:
                    lon, lat = sorted((lat, lon))
                elif lon >= 0 or lat > 0:
                    issue = "hemisfério ambíguo"
            elif pat is DEC:
                lon, lat = sorted(
                    float(x.replace(",", ".").replace(" ", "")) for x in m.groups()
                )
                method = "decimal"
            else:
                a = m.groups()
                h, k = (a[3] or "").upper(), (a[7] or "").upper()

                def val(b):
                    d, mi, se, _ = b
                    sec = float(se.replace(",", ".").replace(" ", ""))
                    if int(mi) >= 60 or sec >= 60:
                        return None
                    return int(d) + int(mi) / 60 + sec / 3600

                u, v = val(a[:4]), val(a[4:])
                method = "DMS"
                lon = lat = None
                if u is None or v is None:
                    issue = "ângulo inválido"
                elif h in ("N", "S") and k in ("W", "O"):
                    lat, lon = u * (1 if h == "N" else -1), -v
                elif k in ("N", "S") and h in ("W", "O"):
                    lat, lon = v * (1 if k == "N" else -1), -u
                elif h in ("", "S") and k in ("", "W", "O") and u < 34 and v >= 34:
                    lat, lon = -u, -v
                    method = "DMS inferido"
                else:
                    issue = "hemisfério ambíguo"
            if not issue and not (-74.1 <= lon <= -34 and -34 <= lat <= 5.5):
                issue = "fora da janela"
            yield (
                m,
                method,
                issue,
                round(lon, 6) if lon is not None else None,
                round(lat, 6) if lat is not None else None,
            )


def extract(root, originals, edition):
    blocks = read(root / "full_review/versions.csv")
    registry = {r["block_id"]: r for r in read(root / "registry.csv")}
    years = {r["block_id"]: r["year"] for r in read(edition / "benchmarks.csv")}
    names = {r["block_id"].split("#")[0]: r["pdf"] for r in blocks}
    names.update({r["document_id"]: r["pdf"] for r in read(root / "without_block.csv")})
    inventory = {r["document_id"]: r for r in read(root / "full_review/documents.csv")}
    require(names.keys() == inventory.keys(), "inventário documental divergente")
    paths = locate(originals, set(names))
    require(
        names and names.keys() == paths.keys(), "faltam originais ou hashes divergentes"
    )
    index = defaultdict(list)
    for b in blocks:
        for n in range(int(b["start"]), int(b["end"]) + 1):
            index[b["block_id"].split("#")[0], n].append(b["block_id"])
    docs = []
    obs = []
    refs = []
    unresolved = []
    labels = []
    for uid, pdf in sorted(names.items()):
        if len(docs) % 40 == 0:
            print("PDF", len(docs), "/", len(names), flush=True)
        total = 0
        with fitz.open(paths[uid]) as doc:
            for n, page in enumerate(doc, 1):
                total += 1
                ids = index[uid, n]
                bid = ids[0] if len(ids) == 1 else ""
                base = {
                    "pdf": pdf,
                    "page": n,
                    "document": uid,
                    "block": bid,
                    "year": years.get(bid, ""),
                    "organization": registry.get(bid, {}).get(
                        "organization_candidate", ""
                    ),
                }
                raw = page.get_text()
                t = " ".join(raw.split()).replace("−", "-").replace("‐", "-")
                for c in CAR.finditer(t):
                    code = (
                        c[1].upper()
                        + "-"
                        + c[2]
                        + "-"
                        + re.sub(r"[.\s]", "", c[3]).upper()
                    )
                    refs.append(
                        dict(
                            **base,
                            kind="CAR",
                            value=code,
                            valid_prefix=UF.get(c[2][:2]) == c[1].upper(),
                        )
                    )
                for c in re.finditer(
                    r"\bmatr[ií]cula(?:s)?\s*(?:n[º°o.]?\s*)?[:#-]?\s*(\d[\d.]{2,12})(?!\d)",
                    t,
                    re.IGNORECASE,
                ):
                    refs.append(
                        dict(
                            **base,
                            kind="matrícula candidata",
                            value=c[1].rstrip("."),
                            valid_prefix=None,
                        )
                    )
                for line in raw.splitlines():
                    if re.fullmatch(
                        r"(?:\d{1,3}[.)-]?\s+)?(?:fazenda|faz\.|sítio|estância)\s+[\wÁ-ÿ][\wÁ-ÿ .'-]{2,54}",
                        line.strip(),
                        re.IGNORECASE,
                    ) and not re.search(
                        r"\b(nao|não|foi|tem|possui|evidenciado|que|onde|com|auditada|nome|para|da fazenda|realiza|deve|apresentou|certificada|propriedade|produtor|grupo|endereço)\b",
                        line,
                        re.IGNORECASE,
                    ):
                        labels.append(
                            dict(
                                **base,
                                label=line.strip(),
                                key=norm(re.sub(r"^\d+[.)-]?\s*", "", line.strip())),
                            )
                        )
                residual = list(t)
                for m, method, issue, lon, lat in coords(t):
                    obs.append(
                        dict(
                            **base,
                            method=method,
                            issue=issue,
                            lon=lon,
                            lat=lat,
                            quote=m[0],
                            context=t[max(0, m.start() - 160) : m.start()],
                            point="",
                        )
                    )
                    residual[m.start() : m.end()] = " " * (m.end() - m.start())
                for hit in list(
                    re.finditer(
                        r"\d\s*[°º]\s*\d|[-−]\d{1,2}[.,]\d{4}", "".join(residual)
                    )
                )[:1]:
                    unresolved.append(
                        dict(
                            **base, excerpt=t[max(0, hit.start() - 45) : hit.end() + 65]
                        )
                    )
        require(total == int(inventory[uid]["pages"]), "número de páginas divergente")
        docs.append({"pdf": pdf, "document": uid, "pages": total})
    return docs, obs, refs, unresolved, labels


def spatial(obs, mesh):
    unique = sorted({(r["lon"], r["lat"]) for r in obs if not r["issue"]})
    require(unique, "nenhuma coordenada")
    pts = sh.points(unique)
    tree = sh.STRtree(pts)
    matches = defaultdict(list)
    info = pyogrio.read_info(mesh)
    require(info["crs"] == "EPSG:4674" and info["features"] > 5500, "malha incompleta")
    for start in range(0, info["features"], 1200):
        meta, _, wkb, fields = pyogrio.raw.read(
            mesh,
            columns=["CD_MUN", "NM_MUN", "SIGLA_UF"],
            skip_features=start,
            max_features=1200,
        )
        attrs = dict(zip(meta["fields"], fields, strict=True))
        for j, i in tree.query(sh.from_wkb(wkb), predicate="contains").T:
            matches[unique[i]].append(
                tuple(attrs[k][j] for k in ("CD_MUN", "NM_MUN", "SIGLA_UF"))
            )
    grouped = defaultdict(list)
    for r in obs:
        r.update(uf_hint="", uf_conflict=False)
        if r["issue"]:
            continue
        key = r["lon"], r["lat"]
        if len(matches[key]) != 1:
            r["issue"] = "fora ou borda da malha"
            continue
        grouped[key].append(r)
    points = []
    for i, (key, rows) in enumerate(sorted(grouped.items()), 1):
        code, city, uf = matches[key][0]
        pid = f"BR{i:04}"
        for r in rows:
            r["point"] = pid
            states = re.findall(
                r"(?:/|–| - |-)\s*(" + "|".join(UF.values()) + r")\b",
                r["context"][-70:],
            )
            r["uf_hint"] = states[-1] if states else ""
            r["uf_conflict"] = bool(states and states[-1] != uf)
        points.append(
            {
                "point": pid,
                "lon": key[0],
                "lat": key[1],
                "uf": uf,
                "municipality": city,
                "ibge": code,
                "explicit": any("inferido" not in r["method"] for r in rows),
                "uf_conflict": any(r["uf_conflict"] for r in rows),
                "pdfs": len({r["pdf"] for r in rows}),
                "mentions": len(rows),
            }
        )
    return points


def parcels(points, obs, path):
    by = defaultdict(list)
    for r in obs:
        if r["point"]:
            by[r["point"]].append(r)
    tree = sh.STRtree([sh.Point(p["lon"], p["lat"]) for p in points])
    matches = []
    covered = set()
    shapes = {}
    with duckdb.connect() as db:
        db.execute("set threads=1")
        db.execute("set memory_limit='450MB'")
        db.execute("set preserve_insertion_order=false")
        codes = sorted({int(p["ibge"]) for p in points})
        for off in range(0, len(codes), 6):
            print("SIGEF", off, len(codes), flush=True)
            q = db.execute(
                "select codigo_parcela,nome_area,cast(data_aprovacao as date),cast(id_municipio as bigint),area_imovel,geometry from read_parquet(?) where id_municipio in (select unnest(?)) and geometry is not null",
                [str(path), codes[off : off + 6]],
            )
            while rows := q.fetchmany(200):
                covered.update(str(v[3]) for v in rows)
                polygons = sh.from_wkt([v[5] for v in rows])
                for i, j in tree.query(polygons, predicate="contains").T:
                    if str(rows[i][3]) != points[j]["ibge"]:
                        continue
                    pid = points[j]["point"]
                    k, title, day, municipality, ha, _ = rows[i]
                    texts = [r for r in by[pid] if named(title or "", r["context"])]
                    earlier = [
                        r
                        for r in texts
                        if day
                        and str(r["year"]).isdigit()
                        and int(r["year"]) > day.year
                        and not r["uf_conflict"]
                        and "inferido" not in r["method"]
                    ]
                    if earlier:
                        poly = sh.make_valid(sh.force_2d(polygons[i]))
                        require(
                            poly.contains(tree.geometries[j]),
                            "ponto fora da geometria corrigida",
                        )
                        shapes[k] = poly
                    matches.append(
                        {
                            "point": pid,
                            "parcel": k,
                            "title": title,
                            "approved": str(day or ""),
                            "ibge": str(municipality),
                            "ha": ha,
                            "name_hit": bool(texts),
                            "prior": bool(earlier),
                            "sources": " | ".join(
                                sorted({f"{r['pdf']} p. {r['page']}" for r in texts})
                            ),
                        }
                    )
    for p in points:
        hits = [r for r in matches if r["point"] == p["point"]]
        p.update(
            sigef_base=p["ibge"] in covered,
            parcels=len(hits),
            name_hits=sum(r["name_hit"] for r in hits),
            prior_hits=sum(r["prior"] for r in hits),
        )
    require(
        len(matches) == len({(r["point"], r["parcel"]) for r in matches}),
        "parcela duplicada",
    )
    return sorted(matches, key=lambda r: (r["point"], r["parcel"])), shapes


def public(cache):
    cache.mkdir(exist_ok=True, parents=True)
    hashes = {}
    for name, url in {
        "mun2024.zip": MESH,
        "uf2024.zip": MESH.replace("Municipios", "UF"),
        **{f"{y}.zip": URLS[f"{y}.zip"] for y in range(2017, 2026)},
    }.items():
        p = cache / name
        if not p.exists():
            with TemporaryDirectory(dir=cache) as d:
                tmp = Path(d) / name
                with (
                    requests.get(url, stream=True, timeout=(30, 180)) as response,
                    tmp.open("wb") as f,
                ):
                    response.raise_for_status()
                    for part in response.iter_content(262144):
                        f.write(part)
                require(zipfile.is_zipfile(tmp), "ZIP inválido")
                tmp.replace(p)
        hashes[name] = digest(p)
    (cache / "time").mkdir(exist_ok=True)
    for y in range(2017, 2026):
        for m in range(1, 13):
            name = f"chirps-v3.0.{y}.{m:02}.tif"
            hashes[name] = obtain(cache / "time", name, RAIN + name)
    return hashes


def in_parcels(shapes, xx, yy, year):
    if not shapes:
        return []
    tree = sh.STRtree(sh.points(xx, yy))
    return [
        {
            "parcel": k,
            "year": year,
            "inside": len(tree.query(shapes[k], predicate="contains")),
        }
        for k in sorted(shapes)
    ]


def environment(points, cache, shapes):
    inside = []
    x = np.array([p["lon"] for p in points])
    y = np.array([p["lat"] for p in points])
    tree = sh.STRtree(sh.points(x, y))
    geod = Geod(ellps="GRS80")
    annual = []
    nearest = np.full(len(points), np.inf)
    for i, j in tree.query(sh.points(x, y), predicate="dwithin", distance=0.002).T:
        if i != j:
            nearest[i] = min(nearest[i], geod.inv(x[i], y[i], x[j], y[j])[2])
    for i, p in enumerate(points):
        p["near100"] = bool(nearest[i] <= 100)
    for year in range(2017, 2026):
        print("Focos e chuva", year, flush=True)
        annual_mm = []
        for m in range(1, 13):
            with rasterio.open(cache / "time" / f"chirps-v3.0.{year}.{m:02}.tif") as ds:
                require(ds.crs.to_epsg() == 4326, "CHIRPS CRS")
                a, b = rasterio.transform.rowcol(ds.transform, x, y)
                vals = ds.read(1)[a, b].astype(float)
                require(
                    np.all((vals >= 0) & (vals < 5000)),
                    "precipitação ausente ou inválida",
                )
                annual_mm.append(vals)
        with zipfile.ZipFile(cache / f"{year}.zip") as z:
            (name,) = [n for n in z.namelist() if n.endswith(".csv")]
            with z.open(name) as f:
                reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig"))
                require(
                    next(reader)[1:5] == ["foco_id", "lat", "lon", "data_pas"],
                    "colunas INPE",
                )
                ids = set()
                xx = []
                yy = []
                days = set()
                for r in reader:
                    if not r:
                        continue
                    require(
                        r[4][:4] == str(year) and r[1] not in ids,
                        "data ou foco duplicado",
                    )
                    ids.add(r[1])
                    days.add(r[4][:10])
                    xx.append(float(r[3]))
                    yy.append(float(r[2]))
        require(len(days) > 300, "ano de focos incompleto")
        inside.extend(in_parcels(shapes, xx, yy, year))
        xx = np.asarray(xx)
        yy = np.asarray(yy)
        j, i = tree.query(sh.points(xx, yy), predicate="dwithin", distance=0.056)
        distances = np.asarray(geod.inv(xx[j], yy[j], x[i], y[i])[2])
        counts = [
            np.bincount(i[distances <= radius], minlength=len(points))
            for radius in (1000, 5000)
        ]
        rain = np.sum(annual_mm, axis=0)
        for k, p in enumerate(points):
            annual.append(
                {
                    "point": p["point"],
                    "year": year,
                    "fire1": int(counts[0][k]),
                    "fire5": int(counts[1][k]),
                    "days_br": len(days),
                    "rain_mm": round(float(rain[k]), 2),
                }
            )
    return annual, inside


def outline(path):
    _, _, features, fields = pyogrio.raw.read(path, columns=["SIGLA_UF"])
    outlines = {}
    for uf, wkb in zip(fields[0], features, strict=True):
        g = sh.from_wkb(wkb).simplify(0.05)
        outlines[uf] = [
            [[round(x, 3), round(y, 3)] for x, y in poly.exterior.coords]
            for poly in sh.get_parts(g)
            if poly.area > 0.01
        ]
    require(len(outlines) == 27, "UF incompleta")
    return outlines


def build(root, originals, sigef):
    base = root / "full_review/synthesis"
    stamp = (base / "LATEST").read_text().strip()
    require(re.fullmatch("[a-f0-9]{16}", stamp), "edição inválida")
    edition = base / stamp
    cache = root.parent / "territory_sources"
    hashes = public(cache)
    docs, obs, refs, res, labels = extract(root, originals, edition)
    points = spatial(obs, cache / "mun2024.zip")
    require(points, "sem pontos em município")
    print("Pontos", len(points), flush=True)
    hits, shapes = parcels(points, obs, sigef) if sigef.is_file() else ([], {})
    for p in points:
        if not sigef.is_file():
            p.update(sigef_base=False, parcels=None, name_hits=None, prior_hits=None)
    annual, inside = environment(points, cache, shapes)
    require(len(inside) == 9 * len(shapes), "série das parcelas incompleta")
    require(
        len(annual)
        == len(points) * 9
        == len({(r["point"], r["year"]) for r in annual}),
        "painel inconsistente",
    )
    for r in docs:
        rows = [x for x in obs if x["document"] == r["document"]]
        places = {x["point"] for x in rows if x["point"]}
        r.update(
            points=len(places),
            explicit=len(
                {
                    x["point"]
                    for x in rows
                    if x["point"] and "inferido" not in x["method"]
                }
            ),
            issues=sum(bool(x["issue"]) for x in rows),
            pending_pages=sum(x["document"] == r["document"] for x in res),
            farm_labels=len(
                {x["key"] for x in labels if x["document"] == r["document"]}
            ),
            states=" | ".join(
                sorted({p["uf"] for p in points if p["point"] in places})
            ),
        )
    tables = {
        "documents": docs,
        "points": points,
        "observations": obs,
        "identifiers": refs,
        "unparsed": res,
        "farm_labels": labels,
        "sigef": hits,
        "annual": annual,
        "parcel_fires": inside,
    }
    out = root / "national"
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as d:
        tmp = Path(d) / "data"
        tmp.mkdir()
        for k, rows in tables.items():
            if rows:
                write(tmp / (k + ".csv"), rows, list(rows[0]))
        data = {
            k: tables[k]
            for k in (
                "documents",
                "points",
                "observations",
                "annual",
                "sigef",
                "parcel_fires",
            )
        }
        data["outlines"] = outline(cache / "uf2024.zip")
        data["organizations"] = sorted(
            {r["organization"] for r in obs if r["organization"] and r["point"]}
        )
        (tmp / "br.json").write_text(
            json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf8"
        )
        (tmp / "parcel_candidates.geojson").write_text(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": sh.geometry.mapping(shapes[k]),
                            "properties": {"parcel": k},
                        }
                        for k in sorted(shapes)
                    ],
                }
            ),
            encoding="utf8",
        )
        where = {r["point"]: r for r in points}
        features = [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                "properties": r,
            }
            for r in where.values()
        ]
        (tmp / "points.geojson").write_text(
            json.dumps(
                {"type": "FeatureCollection", "features": features}, ensure_ascii=False
            ),
            encoding="utf8",
        )
        manifest = {
            "edition": stamp,
            "source": digest(edition / "manifest.json"),
            "inputs": hashes,
            "code": digest(Path(__file__)),
            "sigef": digest(sigef) if sigef.is_file() else None,
            "counts": {k: len(v) for k, v in tables.items()},
            "files": {q.name: digest(q) for q in sorted(tmp.iterdir())},
        }
        dest = tmp / "manifest.json"
        dest.write_text(json.dumps(manifest, indent=2), encoding="utf8")
        key = digest(dest)[:16]
        folder = out / key
        if not folder.exists():
            tmp.rename(folder)
        require(
            digest(folder / "manifest.json") == digest(dest) if dest.exists() else True,
            "manifesto alterado",
        )
        require(
            all(digest(folder / name) == h for name, h in manifest["files"].items()),
            "arquivos alterados",
        )
        latest = Path(d) / "LATEST"
        latest.write_text(key, encoding="utf8")
        latest.replace(out / "LATEST")
        print(manifest["counts"], folder, flush=True)
