"""Geometric evidence, never an automatic certification decision."""

import json
import re
import unicodedata
from collections import defaultdict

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


def citations(geo, folder):
    paths = t.locate(folder, {x["block"].split("#")[0] for x in geo["links"]})
    out = defaultdict(list)
    for r in geo["links"]:
        with fitz.open(paths[r["block"].split("#")[0]]) as doc:
            page = " ".join(doc[r["page"] - 1].get_text().split())
            head = " ".join(
                doc[j].get_text() for j in range(max(0, r["page"] - 5), r["page"])
            )
        before, sep, after = page.partition(r["quote"])
        require(sep and not after.count(sep), "coordenada ambígua")
        ha = number(after) if "AREA TOTAL DA PROPRIEDADE" in norm(head) else None
        out[r["point"], r["year"]].append((before[-160:], ha, r["pdf"], r["page"]))
    return out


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


def reconcile(cache, geo, folder, sigef):
    cited = citations(geo, folder)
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
            old = earlier(cars, yr)
            areas = sorted({a for _, a, *_ in v if a})
            ha = areas[0] if len(areas) == 1 else None

            def error(r, ha=ha):
                return 100 * abs(r["area"] - ha) / ha if ha else None

            close = [z for z in old if ha and error(z[1]) <= 2]
            base = close if len(close) == 1 else old

            def prior(r, yr=yr, v=v):
                return (
                    r["approved"][:4].isdigit()
                    and int(r["approved"][:4]) < yr
                    and any(named(r["title"], b) for b, *_ in v)
                )

            hit = [(g, r) for g, r in sf if prior(r)]
            row = {
                "point": key,
                "year": yr,
                "area_hint": ha,
                "source": " | ".join(sorted({f"{pdf} p. {n}" for _, _, pdf, n in v})),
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
            links.append(row)
            if len(base) != 1:
                continue
            cg, cr = base[0]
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
                continue
            union = sh.union_all([g for g, r in group])
            pct = iou(a, project(union))
            row.update(
                group_n=len(group),
                group_iou=pct,
                parcel_ids="|".join(r["parcel"] for g, r in group),
            )
            if ha and error(cr) <= 2 and pct >= 90 and hit and union.contains(x):
                uid = key + "-" + str(yr)
                row["concordant"] = True
                geoms[uid] = cg
                add(cg, layer="CAR", uid=uid)
                add(union, layer="SIGEF", uid=uid)
                for g, r in group:
                    add(g, layer="parcela", uid=uid, **r)
                for g, r in cars:
                    if r.get("status_imovel") == "AT":
                        add(g, layer="atual", uid=uid)
    return links, inventory, features, geoms
