"""Análise descritiva por auditoria candidata, sem alterar os escores."""

import json
import math
import random
from collections import Counter, defaultdict
from itertools import combinations, groupby
from pathlib import Path
from statistics import mean, median

from .domain import codes
from .storage import read, write

P = ["P" + str(i) for i in range(1, 6)]


def ratio(x, n):
    return round(100 * x / n, 3) if n else None


def balance(cnt):
    c, n, s, u, a = (cnt.get(k, 0) for k in ("C", "NC", "SE", "U", "NA"))
    d = c + n + s
    b = c - n - s
    return {
        "C": c,
        "NC": n,
        "SE": s,
        "U": u,
        "NA": a,
        "resolved": d,
        "points": b if d else None,
        "score": ratio(b, d),
        "coverage": ratio(d, d + u),
        "low": ratio(b - u, d + u),
        "high": ratio(b + u, d + u),
    }


def ranks(x):
    out = [0] * len(x)
    for _, idx in groupby(sorted(range(len(x)), key=x.__getitem__), key=x.__getitem__):
        ids = list(idx)
        for i in ids:
            out[i] = ids
    order = sorted(range(len(x)), key=x.__getitem__)
    pos = {j: i for i, j in enumerate(order)}
    return [mean(pos[j] for j in ids) - (len(x) - 1) / 2 for ids in out]


def correlations(rows):
    rng = random.Random(2612)
    result = []
    for cohort in ["todos", "com_registro"]:
        sub = [r for r in rows if cohort == "todos" or r["events"]]
        for a, b in combinations(P, 2):
            x, y = [ranks([r[k] / r["audits"] for r in sub]) for k in (a, b)]
            denom = math.hypot(*x) * math.hypot(*y)
            rho = p = None
            if denom:
                dot = sum(i * j for i, j in zip(x, y, strict=True))
                rho = round(dot / denom, 4)
                hits = 0
                for _ in range(4999):
                    rng.shuffle(y)
                    hits += abs(sum(i * j for i, j in zip(x, y, strict=True))) >= abs(
                        dot
                    )
                p = (hits + 1) / 5000
            result.append(
                {
                    "cohort": cohort,
                    "n": len(x),
                    "a": a,
                    "b": b,
                    "rho": rho,
                    "p": p,
                    "holm": None,
                }
            )
    prev = 0
    for i, r in enumerate(
        sorted(result, key=lambda r: r["p"] if r["p"] is not None else 2)
    ):
        if r["p"] is not None:
            prev = min(1, max(prev, r["p"] * (len(result) - i)))
            r["holm"] = round(prev, 5)
    active = sorted(
        (r for r in rows if r["events"]), key=lambda r: (-r["events"], r["org_key"])
    )
    for cohort, sub in [
        ("cinco", [r for r in active if r["events"] >= 5]),
        ("sem_top", active[5:]),
    ]:
        for a, b in combinations(P, 2):
            x, y = [ranks([r[k] / r["audits"] for r in sub]) for k in (a, b)]
            denom = math.hypot(*x) * math.hypot(*y)
            rho = (
                round(sum(i * j for i, j in zip(x, y, strict=True)) / denom, 4)
                if denom
                else None
            )
            result.append(
                {
                    "cohort": cohort,
                    "n": len(x),
                    "a": a,
                    "b": b,
                    "rho": rho,
                    "p": None,
                    "holm": None,
                }
            )
    return result


def ward(vectors):
    # Ward sobre raízes das participações fracionadas por princípio.
    n = len(vectors)
    members = [(i,) for i in range(n)]
    centers = dict(zip(members, vectors, strict=True))
    trials = []
    while len(members) > 2:

        def cost(pair):
            a, b = pair
            return (
                math.dist(centers[a], centers[b]) ** 2
                * len(a)
                * len(b)
                / (len(a) + len(b))
            )

        a, b = min(combinations(members, 2), key=cost)
        members.remove(a)
        members.remove(b)
        centers[a + b] = [mean(vectors[i][j] for i in a + b) for j in range(5)]
        members.append(a + b)
        if 2 <= len(members) <= 5:
            sil = []
            for g in members:
                for i in g:
                    if len(g) == 1:
                        sil.append(0)
                        continue
                    inner = mean(math.dist(vectors[i], vectors[j]) for j in g if j != i)
                    outer = min(
                        mean(math.dist(vectors[i], vectors[j]) for j in h)
                        for h in members
                        if h != g
                    )
                    sil.append((outer - inner) / max(inner, outer, 1e-12))
            trials.append((mean(sil), members.copy()))
    valid = [t for t in trials if min(map(len, t[1])) >= 3 and t[0] > 0]
    best = max(valid, key=lambda t: (t[0], -len(t[1])))[1] if valid else []
    return best, [
        {
            "k": len(g),
            "silhouette": round(s, 4),
            "minimum": min(map(len, g)),
            "selected": int(g == best),
        }
        for s, g in trials
    ]


def groupby_key(items, k):
    d = defaultdict(list)
    for r in items:
        d[r[k]].append(r)
    return d


def intervals(rows):
    # Reamostragem por organização, preservando todas as auditorias do nome.
    groups = list(groupby_key(rows, "org_key").values())
    pairs = [
        (sum(r["C"] - r["NC"] - r["SE"] for r in g), sum(r["resolved"] for r in g))
        for g in groups
    ]
    rng = random.Random(20261226)
    vals = []
    for _ in range(2000):
        draw = rng.choices(pairs, k=len(groups))
        score = ratio(sum(x for x, y in draw), sum(y for x, y in draw))
        if score is not None:
            vals.append(score)
    vals.sort()
    if len(groups) < 8 or len(vals) < 1900:
        return [None, None]
    return [vals[int((len(vals) - 1) * q)] for q in (0.025, 0.975)]


def build(out):
    units = {r["unit"]: r for r in read(out / "units.csv")}
    criteria = read(out / "unit_criteria.csv")
    events = defaultdict(list)
    seen = set()
    for r in read(out / "event_links.csv"):
        if r["scope"] == "production" and r["stratum"] == "base":
            if r["event_id"] in seen:
                raise ValueError("Evento duplicado")
            seen.add(r["event_id"])
            events[r["observation"]].append(r)
    details = []
    audits = []
    by_unit = groupby_key(criteria, "unit")
    if set(by_unit) != set(units) or set(events) - set(units):
        raise ValueError("Unidades divergentes")
    for k, u in sorted(units.items()):
        sub = by_unit[k]
        if sorted(x["criterion"] for x in sub) != sorted(codes):
            raise ValueError("Grade de critérios divergente")
        base = {
            f: u[f]
            for f in [
                "unit",
                "org_key",
                "name",
                "year",
                "version",
                "certificate",
                "pdfs",
            ]
        }
        count = Counter()
        parts = Counter()
        for e in events[k]:
            cs = {i.rsplit(".", 1)[0] for i in e["indicators"].split()}
            count.update(cs)
            ps = {"P" + c.split(".")[0] for c in cs} & set(P)
            for p in ps:
                parts[p] += 1 / len(ps)
        if len(events[k]) != int(u["candidate_events"]):
            raise ValueError("Total de eventos divergente")
        for r in sub:
            details.append(
                dict(
                    **base,
                    criterion=r["criterion"],
                    status=r["status"],
                    events=count[r["criterion"]],
                )
            )
        audits.append(
            dict(
                **base,
                **balance(Counter(x["status"] for x in sub)),
                events=len(events[k]),
                **{p: parts[p] for p in P},
            )
        )
    if not audits:
        raise ValueError("Não há auditorias no recorte principal")
    annual = []
    matrix = []
    companies = []
    paired = []
    years = groupby_key(audits, "year")
    for y in [*sorted(years), "Total"]:
        rows = audits if y == "Total" else years[y]
        org = groupby_key(rows, "org_key")
        lo, hi = intervals(rows)
        scores = [r["score"] for r in rows if r["score"] is not None]
        totals = {k: sum(r[k] for r in rows) for k in ("C", "NC", "SE", "U", "NA")}
        summed = balance(totals)
        annual.append(
            dict(
                year=y,
                version=" / ".join(sorted({r["version"] for r in rows})),
                audits=len(rows),
                names=len(org),
                events=sum(r["events"] for r in rows),
                with_events=sum(bool(r["events"]) for r in rows),
                with_score=len(scores),
                median_score=median(scores) if scores else None,
                boot_low=lo,
                boot_high=hi,
                **summed,
            )
        )
        for code in codes:
            cells = [
                r
                for r in details
                if r["criterion"] == code and (r["year"] == y or y == "Total")
            ]
            matrix.append(
                dict(
                    year=y,
                    criterion=code,
                    audits=len(cells),
                    events=sum(r["events"] for r in cells),
                    with_events=sum(bool(r["events"]) for r in cells),
                    **balance(Counter(r["status"] for r in cells)),
                )
            )
        for key, g in sorted(org.items()):
            companies.append(
                dict(
                    year=y,
                    org_key=key,
                    name=g[0]["name"],
                    audits=len(g),
                    years=len({r["year"] for r in g}),
                    events=sum(r["events"] for r in g),
                    **{p: round(sum(r[p] for r in g), 8) for p in P},
                    **balance(
                        {k: sum(r[k] for r in g) for k in ("C", "NC", "SE", "U", "NA")}
                    ),
                )
            )
    for y in sorted(years):
        z = str(int(y) + 1)
        if z not in years:
            continue
        a, b = [{r["org_key"]: r for r in companies if r["year"] == j} for j in (y, z)]
        keys = sorted(a.keys() & b.keys())
        diff = [
            b[k]["score"] - a[k]["score"]
            for k in keys
            if a[k]["score"] is not None and b[k]["score"] is not None
        ]
        up = sum(d > 0 for d in diff)
        down = sum(d < 0 for d in diff)
        n = up + down
        prob = (
            min(1, 2 * sum(math.comb(n, j) for j in range(min(up, down) + 1)) / 2**n)
            if n
            else None
        )
        paired.append(
            {
                "start": y,
                "end": z,
                "shared": len(keys),
                "valid": len(diff),
                "up": up,
                "down": down,
                "ties": len(diff) - n,
                "median_delta": round(median(diff), 2) if diff else None,
                "p_sign": prob,
            }
        )
    totals = {r["year"]: r for r in annual}
    for row in matrix:
        total = totals[row["year"]]
        alt = balance({k: total[k] - row[k] for k in ("C", "NC", "SE", "U", "NA")})
        row["score_without"] = alt["score"]
    profiles = [r for r in companies if r["year"] == "Total"]
    active = [r for r in profiles if r["events"]]
    groups, quality = ward([[math.sqrt(r[p] / r["events"]) for p in P] for r in active])
    for r in profiles:
        r["cluster"] = "Sem registro" if not r["events"] else "Sem grupo"
    for j, ids in enumerate(sorted(groups, key=len, reverse=True), 1):
        for i in ids:
            active[i]["cluster"] = "G" + str(j)
    for r in companies:
        r.setdefault("cluster", "")
    tables = {
        "annual": annual,
        "criteria": matrix,
        "companies": companies,
        "correlations": correlations(profiles),
        "clusters": quality,
        "paired": paired,
        "audits": audits,
        "detail": details,
    }
    folder = out / "analytics"
    folder.mkdir(exist_ok=True)
    for name, rows in tables.items():
        write(folder / (name + ".csv"), rows, list(rows[0]) if rows else ["k"])
    html = Path(__file__).with_name("analytics.html").read_text(encoding="utf8")
    (out / "Estatisticas_RTRS.html").write_text(
        html.replace(
            "/*DATA*/",
            json.dumps(tables, ensure_ascii=False, allow_nan=False).replace(
                "<", "\\u003c"
            ),
        ),
        encoding="utf8",
    )
    return {
        "audits": len(audits),
        "names": len(profiles),
        "events": len(seen),
        "groups": len(groups),
    }
