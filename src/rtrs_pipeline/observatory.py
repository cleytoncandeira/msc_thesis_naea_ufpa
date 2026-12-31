"""Private report. The current matrix is the only input to revised scores."""

import base64
import gzip
import itertools
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

import numpy as np

from . import analytics, second_read, warehouse
from .storage import read
from .synthesis import digest, require


def scores(rows):
    c = Counter(x["status"] for x in rows)
    n = c["C"] + c["NC"]
    return dict(
        **analytics.balance(c),
        observed=analytics.ratio(c["C"] - c["NC"], n),
        classified=analytics.ratio(n, n + c["SE"]),
        direct=analytics.ratio(
            sum(int(x["direct"]) for x in rows), sum(int(x["total"]) for x in rows)
        ),
    )


def pca(x):
    a = np.array(x, dtype=float)
    centered = a - a.mean(axis=0)
    _, s, v = np.linalg.svd(centered, full_matrices=False)
    for row in v:
        if row[np.abs(row).argmax()] < 0:
            row *= -1
    return (
        (centered @ v[:2].T).round(6).tolist(),
        (s[:2] ** 2 / max(float(s @ s), 1e-15) * 100).round(2).tolist(),
        v[:2].round(3).tolist(),
    )


def association(rows):
    rng = np.random.default_rng(1226)
    result = []
    for name in ["events_per_audit", "observed", "repeat_rate"]:
        sub = [x for x in rows if x[name] is not None and x["direct"] is not None]
        a, b = (
            np.array(analytics.ranks([x[k] for x in sub]), float)
            for k in ("direct", name)
        )
        denom = float(np.linalg.norm(a) * np.linalg.norm(b))
        rho = p = None
        if denom and len(sub) >= 8:
            rho = float(a @ b / denom)
            hits = sum(
                abs(a @ rng.permutation(b)) >= abs(a @ b) - 1e-9 for _ in range(4999)
            )
            p = (hits + 1) / 5000
        result.append({"key": name, "n": len(sub), "rho": rho, "p": p, "holm": None})
    prev = 0
    for j, r in enumerate(sorted(result, key=lambda r: r["p"] or 2)):
        if r["p"] is not None:
            prev = max(prev, min(1, r["p"] * (3 - j)))
            r["holm"] = round(prev, 5)
    return result


def analysis(matrix, units, events):
    by = analytics.groupby_key(matrix, "unit")
    require(
        set(by) == set(units)
        and len(matrix) == 28 * len(by)
        and all(
            sorted(x["criterion"] for x in g) == sorted(analytics.codes)
            for g in by.values()
        ),
        "grade incompleta",
    )
    by_event = analytics.groupby_key(events, "unit")
    require(
        not (set(by_event) - set(by))
        and len({e["event_id"] for e in events}) == len(events),
        "eventos sem unidade ou duplicados",
    )
    audits = []
    for uid, u in sorted(units.items()):
        es = by_event.get(uid, [])
        require(len(es) == int(u["candidate_events"]), "total de eventos divergente")
        group = by[uid]
        require(
            all(r["year"] == u["year"] and r["version"] == u["version"] for r in group),
            "ano ou versão divergente",
        )
        audits.append(
            dict(
                unit=uid,
                name=u["name"],
                org_key=u["org_key"],
                year=u["year"],
                version=u["version"],
                events=len(es),
                **scores(group),
            )
        )
    companies = []
    for key, g in sorted(analytics.groupby_key(audits, "org_key").items()):
        years = defaultdict(set)
        parts = Counter()
        n = 0
        for a in g:
            for e in by_event.get(a["unit"], []):
                n += 1
                ps = set()
                for i in set(e["indicators"].split()):
                    if i.rsplit(".", 1)[0] in analytics.codes:
                        years[a["version"], i].add(a["year"])
                        ps.add("P" + i[0])
                for p in ps:
                    parts[p] += 1 / len(ps)
        recurring = sum(len(s) > 1 for s in years.values())
        ny = len({a["year"] for a in g})
        comparable = any(
            len({x["year"] for x in z}) > 1
            for z in analytics.groupby_key(g, "version").values()
        )
        eligible = [
            s
            for (v, i), s in years.items()
            if len({x["year"] for x in g if x["version"] == v}) >= 2
        ]
        companies.append(
            dict(
                name=g[0]["name"],
                org_key=key,
                audits=len(g),
                years=ny,
                events=n,
                events_per_audit=n / len(g),
                recurring=recurring,
                repeat_rate=analytics.ratio(recurring, len(eligible))
                if comparable
                else None,
                **{p: parts[p] for p in analytics.P},
                **scores([x for a in g for x in by[a["unit"]]]),
            )
        )
    active = [x for x in companies if sum(x[p] for p in analytics.P)]
    vectors = [
        [math.sqrt(x[p] / sum(x[k] for k in analytics.P)) for p in analytics.P]
        for x in active
    ]
    groups, quality = analytics.ward(vectors)
    for num, ids in enumerate(sorted(groups, key=len, reverse=True), 1):
        for i in ids:
            active[i]["cluster"] = num
    var = loadings = []
    if len(active) >= 3:
        coords, var, loadings = pca(vectors)
        for x, pt in zip(active, coords, strict=True):
            x["xy"] = pt
    annual = []
    for y, g in sorted(analytics.groupby_key(audits, "year").items()):
        annual.append(
            dict(
                year=y,
                version=g[0]["version"],
                audits=len(g),
                names=len({a["org_key"] for a in g}),
                interval=analytics.intervals(g),
                **scores([r for a in g for r in by[a["unit"]]]),
            )
        )
    paired = []
    for prev, now in itertools.pairwise(annual):
        if prev["version"] != now["version"] or int(prev["year"]) + 1 != int(
            now["year"]
        ):
            continue
        old, new = [
            {
                k: scores([r for a in g for r in by[a["unit"]]])["score"]
                for k, g in analytics.groupby_key(
                    [x for x in audits if x["year"] == yr["year"]], "org_key"
                ).items()
            }
            for yr in (prev, now)
        ]
        diffs = [
            new[k] - old[k]
            for k in old.keys() & new.keys()
            if None not in (new[k], old[k])
        ]
        up = sum(x > 0 for x in diffs)
        down = sum(x < 0 for x in diffs)
        n = up + down
        prob = (
            min(1, 2 * sum(math.comb(n, i) for i in range(min(up, down) + 1)) / 2**n)
            if n
            else None
        )
        paired.append(
            [
                prev["year"],
                now["year"],
                len(diffs),
                up,
                down,
                len(diffs) - n,
                median(diffs) if diffs else None,
                prob,
            ]
        )
    return {
        "companies": companies,
        "annual": annual,
        "paired": paired,
        "quality": quality,
        "variance": var,
        "loadings": loadings,
        "associations": association(companies),
        "correlations": analytics.correlations(companies),
        "audits": audits,
    }


def dataset(root, edition):
    out = root / "full_review"
    meta = json.loads((edition / "manifest.json").read_text(encoding="utf8"))
    for k, v in meta["files"].items():
        require(
            Path(k).name == k and digest(edition / k) == v,
            "arquivo da síntese alterado · " + k,
        )
    for name in ["units", "action_history", "event_links"]:
        path = "full_review/" + name + ".csv"
        source = {k.replace("\\", "/"): v for k, v in meta["inputs"].items()}
        require(
            digest(root / path) == source.get(path), "síntese desatualizada · " + name
        )
    units = {x["unit"]: x for x in read(out / "units.csv")}
    events = {x["event_id"]: x for x in read(out / "action_history.csv")}
    records = []
    for x in read(out / "event_links.csv"):
        if x["scope"] == "production" and x["stratum"] == "base":
            e = events[x["event_id"]]
            records.append(
                dict(
                    unit=x["observation"],
                    **{
                        k: e[k]
                        for k in (
                            "event_id",
                            "severity",
                            "indicators",
                            "action",
                            "response",
                            "finding",
                            "sources",
                        )
                    },
                )
            )
    rows = read(edition / "matrix.csv")
    require(
        dict(Counter(r["status"] for r in rows)) == meta["states"],
        "classes incompatíveis",
    )
    return dict(
        edition=edition.name,
        meta=meta,
        events=records,
        rows=[
            {
                k: x[k]
                for k in (
                    "unit",
                    "criterion",
                    "status",
                    "reason",
                    "direct",
                    "total",
                    "inter",
                    "tension",
                )
            }
            for x in rows
        ],
        **analysis(rows, units, records),
    )


def pages(root, edition, temp):
    out = root / "full_review"
    nc = root / "nc_history"
    yield "sintese", (edition / "Sintese_RTRS.html").read_text(encoding="utf8")
    if (edition / "second_read.csv").exists():
        rows = read(edition / "second_read.csv")
        page = temp / "Revisao_RTRS.html"
        second_read.render(page, second_read.score_rows(rows), rows)
    else:
        page = out / "Revisao_RTRS.html"
    yield "revisao", page.read_text(encoding="utf8")
    for tag, path in [
        ("evidencia", out / "Evidencia_RTRS.html"),
        ("historico", nc / "Observatorio_NC_RTRS.html"),
        ("paginas", nc / "Conferencia_RTRS.html"),
        ("cobertura", out / "Observatorio_Cobertura_RTRS.html"),
        ("primeira", out / "Estatisticas_RTRS.html"),
    ]:
        html = path.read_text(encoding="utf8")
        if tag == "evidencia" and 'href="Revisao_RTRS.html"' not in html:
            html = html.replace(
                "<h1>", '<a href="Revisao_RTRS.html">Segunda leitura →</a><h1>', 1
            )
        yield tag, html
    page = root / "Observatorio_RTRS.html"
    if page.exists():
        yield "arquivo", page.read_text(encoding="utf8")
    else:
        with warehouse.duckdb.connect(str(root / "rtrs.duckdb"), read_only=True) as db:
            yield "arquivo", warehouse.dashboard(db, root.name)
    partial = out / "Revisao_RTRS.partial.html"
    if partial.is_file() and (out / "second_read.partial.csv").exists():
        yield "piloto", partial.read_text(encoding="utf8")


def bundle(html):
    for path, tag in [
        ("Estatisticas_RTRS", "primeira"),
        ("Evidencia_RTRS", "evidencia"),
        ("Revisao_RTRS", "revisao"),
    ]:
        html = html.replace(
            'href="' + path + '.html"',
            f"""href="#" onclick="parent.postMessage('rtrs:{tag}','*');return false" """,
        )
    return base64.b64encode(
        gzip.compress(html.encode(), compresslevel=6, mtime=0)
    ).decode("ascii")


def build(root):
    base = root / "full_review/synthesis"
    if not (base / "LATEST").is_file():
        raise SystemExit("Execute pipeline.py --synthesis primeiro.")
    stamp = (base / "LATEST").read_text().strip()
    require(re.fullmatch("[0-9a-f]{16}", stamp), "edição inválida")
    edition = base / stamp
    data = dataset(root, edition)
    br = root / "national"
    if (br / "LATEST").is_file():
        code = (br / "LATEST").read_text().strip()
        require(re.fullmatch("[a-f0-9]{16}", code), "edição nacional inválida")
        folder = br / code
        require(
            digest(folder / "manifest.json")[:16] == code, "manifesto nacional alterado"
        )
        meta = json.loads((folder / "manifest.json").read_bytes())
        if meta["edition"] == stamp and meta["source"] == digest(
            edition / "manifest.json"
        ):
            require(
                meta["files"]["br.json"] == digest(folder / "br.json"),
                "base nacional alterada",
            )
            data["national"] = json.loads((folder / "br.json").read_bytes())
            if (folder / "brazil/LATEST").is_file():
                from .agents import latest

                country, info = latest(folder / "brazil")
                panel = country / "panel.json"
                require(
                    info["source"] == meta["files"]["br.json"]
                    and digest(panel) == info["files"]["panel.json"],
                    "comparação nacional incompatível",
                )
                data["brazil"] = json.loads(panel.read_bytes())
            env = folder / "landscape"
            if (env / "LATEST").is_file():
                key = (env / "LATEST").read_text().strip()
                require(re.fullmatch("[a-f0-9]{16}", key), "edição ambiental inválida")
                manifest = env / key / "manifest.json"
                require(digest(manifest)[:16] == key, "manifesto ambiental alterado")
                info = json.loads(manifest.read_bytes())
                panel = env / key / "panel.json"
                require(
                    info["source"] == meta["files"]["br.json"]
                    and digest(panel) == info["files"]["panel.json"],
                    "painel ambiental incompatível",
                )
                data["landscape"] = json.loads(panel.read_bytes())
    geo = root / "territory"
    if (geo / "LATEST").is_file():
        key = (geo / "LATEST").read_text().strip()
        require(re.fullmatch("[0-9a-f]{16}", key), "edição territorial inválida")
        folder = geo / key
        manifest = folder / "manifest.json"
        require(digest(manifest)[:16] == key, "manifesto territorial alterado")
        meta = json.loads(manifest.read_bytes())
        if meta["edition"] == stamp and meta["synthesis"] == digest(
            edition / "manifest.json"
        ):
            require(
                digest(folder / "geo.json") == meta["files"]["geo.json"],
                "dados territoriais alterados",
            )
            data["geo"] = json.loads((folder / "geo.json").read_bytes())
            orbit = folder / "orbit"
            if (orbit / "LATEST").exists():
                version = (orbit / "LATEST").read_text().strip()
                require(
                    re.fullmatch("[a-f0-9]{16}", version), "versão orbital inválida"
                )
                record = orbit / version / "manifest.json"
                require(digest(record)[:16] == version, "manifesto orbital inválido")
                manifest_geo = json.loads(record.read_bytes())
                path = orbit / version / "orbit.json"
                require(
                    manifest_geo["territory"] == key
                    and digest(path) == manifest_geo["files"]["orbit.json"],
                    "painel orbital divergente",
                )
                data["orbit"] = json.loads(path.read_bytes())
                series = path.parent / "chronology"
                if (series / "LATEST").is_file():
                    latest = (series / "LATEST").read_text().strip()
                    require(re.fullmatch("[a-f0-9]{16}", latest), "edição inválida")
                    m = series / latest / "manifest.json"
                    require(digest(m)[:16] == latest, "manifesto da série alterado")
                    extra = json.loads(m.read_bytes())
                    payload = m.parent / "long.json"
                    require(
                        extra["orbit"] == version
                        and digest(payload) == extra["files"]["long.json"],
                        "série divergente",
                    )
                    data["longitudinal"] = json.loads(payload.read_bytes())
        else:
            print("Outra edição territorial. Refaça --territory para incluí-la.")
    if (root / "agents/LATEST").is_file():
        from .agents import current

        team = current(root)
        if team:
            data["agents"] = team
    if (root / "closing/LATEST").is_file():
        from .closing import active

        final = active(root, edition)
        if final:
            data["closing"] = final
            if (root / "expansion" / "source.txt").is_file():
                from .expansion import produce

                data["expansion"] = produce(root)
    page = root / "Observatorio_Integrado_RTRS.html"
    before, after = (
        Path(__file__)
        .with_name("observatory.html")
        .read_text(encoding="utf8")
        .replace(
            "/*GEOGRAPHY*/",
            Path(__file__).with_name("territory.js").read_text(encoding="utf8")
            + "\n"
            + Path(__file__).with_name("orbit.js").read_text(encoding="utf8")
            + "\n"
            + Path(__file__).with_name("chronology.js").read_text(encoding="utf8")
            + "\n"
            + Path(__file__).with_name("national.js").read_text(encoding="utf8")
            + "\n"
            + Path(__file__).with_name("expansion.js").read_text(encoding="utf8"),
        )
        .split("/*BUNDLE*/")
    )
    with TemporaryDirectory(dir=root) as d:
        tmp = Path(d) / page.name
        with tmp.open("w", encoding="utf8") as f:
            f.write(before)
            f.write(
                json.dumps(
                    data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                ).replace("<", r"\u003c")
            )
            f.write(";const packed={")
            for tag, html in pages(root, edition, Path(d)):
                require(bool(html), "painel vazio · " + tag)
                f.write(tag + ':"' + bundle(html) + '",')
            f.write("};" + after)
        tmp.replace(page)
    return page
