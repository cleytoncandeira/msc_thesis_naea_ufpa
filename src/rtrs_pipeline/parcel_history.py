"""Geometric evidence, never an automatic certification decision."""

import json
import re
import unicodedata
from collections import defaultdict
from datetime import date

import duckdb
import fitz
import shapely as sh
from shapely.ops import transform

from . import territory as t
from .synthesis import require


def norm(s):
    return " ".join(
        re.findall(
            "[A-Z0-9]+",
            "".join(
                c
                for c in unicodedata.normalize("NFD", s.upper())
                if not unicodedata.combining(c)
            ),
        )
    )


def named(title, context):
    root = re.split(r"\s+[-?]|\b(?:MATR|PARTE|PARCELA|GLEBA|LOTE)\b", title.upper())[0]
    root = re.sub(r"^(?:FAZENDA|FAZ|SITIO) ", "", norm(root))
    root = re.sub(r" [IVX]+$", "", root)
    return len(root) >= 4 and bool(
        re.search(
            r"(?:^| )(?:FAZENDA |FAZ |[0-9]{1,2} )" + re.escape(root) + r"(?: |$)",
            norm(context),
        )
    )


def number(text):
    m = re.match(
        r"^\s*\.?\s*(\d{1,3}(?:\.\d{3})+(?:,\s*\d{1,4})?|\d{3,6}(?:,\s*\d{1,4})?)(?=\s|$)",
        text,
    )
    return (
        float(m[1].replace(".", "").replace(" ", "").replace(",", ".")) if m else None
    )


def audit_start(text, year):
    text = unicodedata.normalize("NFC", text).replace(" à ", " a ")
    starts = set()
    for m in re.finditer(
        r"\b(\d{1,2})(?:/(\d\d)(?:/(\d{4}))?)?\s+a\s+(\d{1,2})/(\d\d)/(\d{4})\b",
        text,
        re.IGNORECASE,
    ):
        d, mo, y, end, month, last = m.groups()
        try:
            start = date(int(y or last), int(mo or month), int(d))
            finish = date(int(last), int(month), int(end))
        except ValueError:
            continue
        if start.year == year and 0 <= (finish - start).days <= 31:
            starts.add(start.isoformat())
    return next(iter(starts)) if len(starts) == 1 else None


def roster(pages, point):
    # DMS rows without a hemisphere in a Brazilian property list.
    import math

    axis = r"""(\d{1,3})°\s*(\d{1,2})['’]\s*(\d{1,2}(?:[.,]\d+)?)['’"”]+"""
    found = []
    for j, page in enumerate(pages):
        if "AREA TOTAL DA PROPRIEDADE" not in norm(" ".join(pages[: j + 1])):
            continue
        for m in re.finditer(
            r"Latitude\s+" + axis + r"\s+Longitude\s+" + axis, page, re.IGNORECASE
        ):
            a, b, c, d, e, f = [float(x.replace(",", ".")) for x in m.groups()]
            if max(b, c, e, f) >= 60:
                continue
            lat, lon = -a - b / 60 - c / 3600, -d - e / 60 - f / 3600
            dist = 111320 * math.hypot(
                lat - point["lat"], (lon - point["lon"]) * math.cos(math.radians(lat))
            )
            area = number(page[m.end() :])
            if dist <= 40 and area:
                found.append(
                    (
                        area,
                        j + 1,
                        round(dist, 1),
                        page[max(0, m.start() - 138) : m.start()],
                    )
                )
    return found


def resolve(v, extra):
    areas = {a for _, a, _, _ in v if a}
    chosen = {a for a, _ in extra}
    if len(areas) == 1 and (not chosen or chosen == areas):
        return next(iter(areas)), "direta"
    if len(chosen) == 1 and (not areas or chosen <= areas):
        return next(iter(chosen)), "lista" if not areas else "conflito_resolvido"
    return None, "conflito" if areas or chosen else "ausente"


def citations(geo, folder):
    paths = t.locate(folder, {x["block"].split("#")[0] for x in geo["links"]})
    out = defaultdict(list)
    dates = defaultdict(set)
    evidence = defaultdict(set)
    points = {p["id"]: p for p in geo["points"]}
    memo = {}
    for r in geo["links"]:
        key = r["point"], r["year"]
        path = paths[r["block"].split("#")[0]]
        if path not in memo:
            with fitz.open(path) as doc:
                memo[path] = [" ".join(page.get_text().split()) for page in doc]
        pages = memo[path]
        page = pages[r["page"] - 1]
        head = " ".join(pages[max(0, r["page"] - 5) : r["page"]])
        before, sep, after = page.partition(r["quote"])
        require(sep and not after.count(sep), "coordenada ambígua")
        ha = number(after) if "AREA TOTAL DA PROPRIEDADE" in norm(head) else None
        out[key].append((before[-160:], ha, r["pdf"], r["page"]))
        day = audit_start(pages[0], r["year"])
        if not day:
            for j, body in enumerate(pages[:7], 1):
                for m in re.finditer(
                    r"Data da auditoria\s+(?:De )?([0-9/aà\s\u0300]+)",
                    body,
                    re.IGNORECASE,
                ):
                    d = audit_start(m[1], r["year"])
                    if d:
                        dates[key].add((d, f"{r['pdf']} p. {j}"))
            continue
        dates[key].add((day, r["pdf"] + " p. 1"))
        if ha and r["page"] <= 5:
            evidence[key].add((ha, f"{r['pdf']} p. {r['page']}"))
        # Do not borrow the earlier cycle's list from a later surveillance report.
        if r["page"] <= 6:
            for a, j, dist, context in roster(pages[:4], points[key[0]]):
                name = re.findall(
                    r"\bFAZENDA ([A-Z]{4,}(?: [A-Z]+)?)", norm(before[-160:])
                )
                if (
                    name
                    and any(
                        w in norm(context).split()
                        for w in name[-1].split()[:1]
                        if w not in ("SANTA", "SANTO", "NOSSA")
                    )
                    or name
                    and name[-1] in norm(context)
                ):
                    evidence[key].add((a, f"{r['pdf']} p. {j} ({dist} m)"))
    return out, dates, evidence


def project(g):
    return transform(t.PROJECT, g)


def lookup(path):
    with duckdb.connect() as db:
        rows = db.execute(
            """select codigo_parcela,nome_area,area_imovel,cast(data_aprovacao as date),geometry from read_parquet(?) where id_municipio in (5107925,5106224) order by codigo_parcela""",
            [str(path)],
        ).fetchall()
    require(rows and len(rows) == len({r[0] for r in rows}), "SIGEF vazio ou duplicado")
    return [
        (
            sh.make_valid(sh.force_2d(sh.from_wkt(g))),
            {"parcel": k, "title": name, "ha": area, "approved": str(day)},
        )
        for k, name, area, day, g in rows
    ]


def iou(a, b):
    return round(100 * a.intersection(b).area / a.union(b).area, 4)


def earlier(cars, year):
    old = [(g, r) for g, r in cars if int(r["dat_criacao"][:4]) < year]
    return [
        (g, r)
        for g, r in old
        if r["dat_criacao"]
        == max(v["dat_criacao"] for _, v in old if v["cod_imovel"] == r["cod_imovel"])
    ]


def reason(r):
    if r["concordant"]:
        return "Concordante"
    if not r["area_hint"]:
        return "Área em conflito" if r["area_method"] == "conflito" else "Área ausente"
    if not r["car"]:
        return "CAR ambíguo ou ausente"
    if r["diff_pct"] > 2:
        return "Área diverge"
    if not r["n_sigef"]:
        return "Sem parcela no ponto"
    if not r["name_pre"]:
        return "Nome ou data SIGEF"
    if (r["group_iou"] or 0) < 90:
        return "Sobreposição insuficiente"
    return "Contenção insuficiente"


def reconcile(cache, geo, folder, sigef):
    cited, dates, evidence = citations(geo, folder)
    hist = []
    for k in ("car3", "h5106224", "h5107925"):
        d = json.loads((cache / k).read_bytes())
        t.src.check_layer(d)
        for x in d["features"]:
            if k == "car3" and x["properties"]["status_imovel"] != "AT":
                continue
            hist.append(
                (sh.make_valid(sh.geometry.shape(x["geometry"])), x["properties"])
            )
    catalog = lookup(sigef)

    def tree(items):
        return sh.STRtree([x[0] for x in items])

    caridx = tree(hist)
    idx = tree(catalog)
    links = []
    inventory = []
    features = []
    geoms = {}

    def add(g, **r):
        features.append(
            {"type": "Feature", "geometry": sh.geometry.mapping(g), "properties": r}
        )

    selected = {}
    variants = {}

    def evaluate_pair(cars, yr, by_code, cut, x, v, resolved, sf, key):
        def assess(row, precise):
            old = earlier(cars, yr)
            if precise:
                old = [
                    z
                    for z in earlier(
                        [z for z in by_code if z[1]["dat_criacao"][:10] < cut],
                        yr + 1,
                    )
                    if z[0].intersects(x)
                ]
            areas = sorted({a for _, a, *_ in v if a})
            ha = resolved if precise else (areas[0] if len(areas) == 1 else None)

            def error(r, ha=ha):
                return 100 * abs(r["area"] - ha) / ha if ha else None

            close = [z for z in old if ha and error(z[1]) <= 2]
            base = close if len(close) == 1 else old

            def prior(r, yr=yr, v=v):
                return (
                    r["approved"][:4].isdigit()
                    and r["approved"] < (cut if precise else str(yr))
                    and any(named(r["title"], b) for b, *_ in v)
                )

            hit = [(g, r) for g, r in sf if prior(r)]
            row.update(
                {
                    "point": key,
                    "year": yr,
                    "area_hint": ha,
                    "source": " | ".join(
                        sorted({f"{pdf} p. {n}" for _, _, pdf, n in v})
                    ),
                    "n_car_pre": len(old),
                    "n_sigef": len(sf),
                    "name_pre": len(hit),
                    "car": None,
                    "car_date": None,
                    "car_ha": None,
                    "diff_pct": None,
                    "iou_pct": None,
                    "group_iou": None,
                    "group_n": 0,
                    "parcel_ids": "",
                    "concordant": False,
                }
            )
            if len(base) != 1:
                if precise:
                    variants[key, yr] = old or earlier(cars, yr)
                return None
            cg, cr = base[0]
            if precise:
                selected[key, yr] = cg
            a = project(cg)
            row.update(
                car=cr["cod_imovel"],
                car_date=cr["dat_criacao"][:10],
                car_ha=cr["area"],
                diff_pct=error(cr),
            )
            if len(hit) == 1:
                row["iou_pct"] = iou(a, project(hit[0][0]))
            group = []
            for j in sorted(idx.query(cg, predicate="intersects")):
                sg, sr = catalog[j]
                if prior(sr):
                    b = project(sg)
                    if b.area and b.intersection(a).area > 0.5 * b.area:
                        group.append((sg, sr))
            if not group:
                return None
            union = sh.union_all([g for g, r in group])
            pct = iou(a, project(union))
            row.update(
                group_n=len(group),
                group_iou=pct,
                parcel_ids="|".join(r["parcel"] for g, r in group),
            )
            if ha and error(cr) <= 2 and pct >= 90 and hit and union.contains(x):
                row["concordant"] = True
                return cg, union, group
            return None

        annual = {}
        assess(annual, False)
        row = {}
        result = assess(row, True)
        return annual, row, result

    for i, p in enumerate(geo["points"]):
        x = sh.Point(p["lon"], p["lat"])
        key = f"P{i + 1:02d}"
        sf = [catalog[j] for j in sorted(idx.query(x, predicate="intersects"))]
        cars = [hist[j] for j in sorted(caridx.query(x, predicate="intersects"))]
        refs = sorted((yr, v) for (pair, yr), v in cited.items() if pair == p["id"])
        for g, r in sf:
            rec = dict(
                point=key,
                **r,
                name_hit=any(named(r["title"], b) for _, v in refs for b, *_ in v),
            )
            inventory.append(rec)
            add(g, layer="SIGEF_ponto", **rec)
        for yr, v in refs:
            by_code = [
                z
                for z in hist
                if z[1]["cod_imovel"] in {r["cod_imovel"] for g, r in cars}
            ]
            pair = p["id"], yr
            days = {d for d, _ in dates[pair]}
            cut = next(iter(days)) if len(days) == 1 else f"{yr}-01-01"
            resolved, origin = resolve(v, evidence[pair])

            annual, row, result = evaluate_pair(
                cars, yr, by_code, cut, x, v, resolved, sf, key
            )
            row.update(
                original=annual["concordant"],
                original_area=annual["area_hint"],
                original_iou=annual["group_iou"],
                cutoff=cut,
                cover=" | ".join(sorted(pdf for d, pdf in dates[pair] if d == cut)),
                area_method=origin,
                area_sources=" | ".join(
                    sorted(f"{pdf} p. {n}: {a}" for _, a, pdf, n in v if a)
                    + sorted(f"{source}: {a}" for a, source in evidence[pair])
                ),
                last_approval=None,
                footprint=None,
            )
            row["barrier"] = reason(row)
            links.append(row)
            if result:
                cg, union, group = result
                row["last_approval"] = max(r["approved"] for g, r in group)
                uid = key + "-" + str(yr)
                row["footprint"] = uid
                geoms[uid] = cg
                add(cg, layer="CAR", uid=uid)
                add(union, layer="SIGEF", uid=uid)
                for g, r in group:
                    add(g, layer="parcela", uid=uid, **r)
                for g, r in cars:
                    if r.get("status_imovel") == "AT":
                        add(g, layer="atual", uid=uid)
    # One time series per polygon. Preserve previous IDs where the geometry repeats.
    canonical = {}
    for row in sorted(links, key=lambda z: not z["original"]):
        u = row["footprint"]
        if u:
            rep = next((k for k, g in canonical.items() if g.equals(geoms[u])), u)
            canonical[rep] = geoms[u]
            row["footprint"] = rep
    for row in links:
        g = selected.get((row["point"], row["year"]))
        row["context_id"] = None
        if g is not None:
            uid = next((k for k, h in canonical.items() if g.equals(h)), None)
            if not uid:
                uid = f"H{len(canonical) + 1:02d}"
                canonical[uid] = g
                add(g, layer="contexto", uid=uid)
            row["context_id"] = uid
    for row in links:
        ids = []
        for g, r in variants.get((row["point"], row["year"]), []):
            uid = next((k for k, h in canonical.items() if g.equals(h)), None)
            if not uid:
                uid = f"H{len(canonical) + 1:02d}"
                canonical[uid] = g
                add(g, layer="contexto", uid=uid)
            ids.append(uid)
            add(
                g,
                layer="alternativa",
                uid=uid,
                point=row["point"],
                year=row["year"],
                car=r["cod_imovel"],
                created=r["dat_criacao"],
            )
        row["options"] = "|".join(sorted(set(ids)))
        row["option_reason"] = (
            ("concorrentes" if row["n_car_pre"] else "versão anterior superada")
            if ids
            else ""
        )
    return links, inventory, features, {k: geoms[k] for k in canonical if k in geoms}
