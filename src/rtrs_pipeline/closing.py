"""Versioned descriptive closure. No change to human labels or source scores."""

import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import fitz
import numpy as np
import shapely as sh

from .agents import latest
from .storage import read, write
from .synthesis import digest, require


def checked(folder, manifest, name):
    p = folder / name
    require(digest(p) == manifest["files"][name], f"entrada divergente {name}")
    return p


def flat(t):
    return re.sub("[^a-z0-9]", "", unicodedata.normalize("NFKD", t.lower()))


def locate(needle, pages):
    text = flat(needle)
    if len(text) < 24:
        return "curto"
    for k in range(1, len(pages) + 1):
        for mode in zip(*pages[:k], strict=True):
            s = "".join(mode)
            start = s.find(text)
            if start >= 0 and start < len(mode[0]):
                return "continuo_" + str(k)
    for offset in range(1, len(pages)):
        for k in range(offset + 1, len(pages) + 1):
            for mode in zip(*pages[offset:k], strict=True):
                j = "".join(mode).find(text)
                if 0 <= j < len(mode[0]):
                    return f"deslocado_{offset}_{k}"
    if len(pages) > 1:
        for one, two in zip(*pages[:2], strict=True):
            for n in range(24, min(len(one), len(text) - 24) + 1):
                if one.endswith(text[:n]) and text[n:] in two:
                    return "fragmentos"
    # Ordered fragments never promote a technical match to scientific validation.
    for mode in zip(*pages, strict=True):
        rest = "".join(mode)
        size = len(text)
        pos = 0
        for i in range(0, size, 24):
            part = text[i : i + 24]
            j = rest.find(part, pos)
            if j < 0 or (not i and j >= len(mode[0])):
                break
            pos = j + len(part)
        else:
            return "fragmentos"
    import difflib

    for mode in zip(*pages, strict=True):
        blocks = difflib.SequenceMatcher(
            None, text, "".join(mode), autojunk=False
        ).get_matching_blocks()[:-1]
        if (
            1 < len(blocks) <= 3
            and sum(b.size for b in blocks) == len(text)
            and min(b.size for b in blocks) >= 20
        ):
            return "fragmentos"
    return "pendente"


def pages_check(matrix, second, docs, originals):
    index = {(x["unit"], x["criterion"]): x for x in second}
    hashes = {x["pdf"]: x["document"] for x in docs}
    groups = defaultdict(list)
    for x in matrix:
        if x["reason"] == "verificacao_tecnica":
            t = index[x["unit"], x["criterion"]]
            match = re.fullmatch(r"(.+\.pdf) p\. (\d+) \?", t["sources"])
            require(
                match and match[1] in hashes and Path(match[1]).name == match[1],
                "fonte técnica ambígua",
            )
            groups[match[1]].append((int(match[2]), t))
    result = []
    for name, items in sorted(groups.items()):
        path = originals / name
        require("sha256:" + digest(path) == hashes[name], "PDF divergente")
        with fitz.open(path) as doc:
            cache = {}
            for n, t in items:
                require(1 <= n <= len(doc), "página inválida")
                for j in range(n, min(n + 2, len(doc)) + 1):
                    if j not in cache:
                        p = doc[j - 1]
                        words = p.get_text("words")
                        linear = " ".join(
                            w[4]
                            for w in sorted(
                                words, key=lambda a: (round(a[1] / 3), a[0])
                            )
                        )
                        cache[j] = [
                            flat(s)
                            for s in (p.get_text(), p.get_text(sort=True), linear)
                        ]
                mode = locate(
                    t["passage"], [cache[j] for j in range(n, min(n + 2, len(doc)) + 1)]
                )
                result.append(
                    dict(
                        pdf=name,
                        page=n,
                        unit=t["unit"],
                        criterion=t["criterion"],
                        match=mode,
                        status="SE",
                    )
                )
    return result


def holm(rows):
    prev = 0
    for i, r in enumerate(sorted(rows, key=lambda x: x["p"])):
        prev = max(prev, min(1, (len(rows) - i) * r["p"]))
        r["holm"] = round(prev, 7)


def stratify(rows, step, field):
    groups = defaultdict(list)
    for x in rows:
        groups[x["uf"], math.floor(math.log2(x["ha"] / 100) / step)].append(x)
    strata = []
    mass = np.array([1.0])
    observed = expected = w = t = c = 0.0
    for g in groups.values():
        n = len(g)
        nf = sum(x["fire"] for x in g)
        if nf in (0, n):
            continue
        z = sum(x[field] for x in g)
        both = sum(x[field] * x["fire"] for x in g)
        dist = np.array(
            [
                math.comb(z, k) * math.comb(n - z, nf - k) / math.comb(n, nf)
                for k in range(min(z, nf) + 1)
            ]
        )
        mass = np.convolve(mass, dist)
        observed += both
        expected += nf * z / n
        w += nf * (n - nf) / n
        t += both * (n - nf) / n
        c += (z - both) * nf / n
        strata.append(g)
    require(w and abs(sum(mass) - 1) < 1e-8, "sem suporte ou distribuição inválida")
    prob = mass[
        abs(np.arange(len(mass)) - expected) >= abs(observed - expected) - 1e-10
    ].sum()
    # Municipality cluster bootstrap, recomputing overlap weights and support.
    towns = sorted({x["ibge"] for g in strata for x in g})
    rng = np.random.default_rng(30122026)
    weights = rng.multinomial(len(towns), [1 / len(towns)] * len(towns), size=4999)
    numer = np.zeros(4999)
    den = np.zeros(4999)
    for g in strata:
        a = weights[:, [towns.index(x["ibge"]) for x in g]]
        f = np.array([x["fire"] for x in g], dtype=int)
        l = np.array([x[field] for x in g], dtype=int)
        n = a.sum(axis=1).clip(min=1)
        nf = a @ f
        numer += a @ (f * l) - nf * (a @ l) / n
        den += nf * (n - nf) / n
    require(np.count_nonzero(den) > 4500, "suporte insuficiente no bootstrap")
    lo, hi = np.quantile(100 * numer[den > 0] / den[den > 0], [0.025, 0.975])
    return dict(
        strata=len(strata),
        n=sum(map(len, strata)),
        municipalities=len(towns),
        fire_pct=round(100 * t / w, 3),
        no_fire_pct=round(100 * c / w, 3),
        difference_pp=round(100 * (t - c) / w, 3),
        p=min(float(prob), 1.0),
        low_pp=round(float(lo), 3),
        high_pp=round(float(hi), 3),
    )


def summarize(rows):
    total = len(rows)
    count = lambda k: sum(x[k] for x in rows)
    return dict(
        n=total,
        fire=count("fire"),
        prodes=count("loss"),
        inside=count("core"),
        both=sum(x["fire"] and x["loss"] for x in rows),
        same_year=count("same"),
        water=count("water"),
        triple=sum(x["fire"] and x["loss"] and x["water"] for x in rows),
        fire_repeat=sum(x["fy"] >= 2 for x in rows),
        loss_repeat=sum(x["ly"] >= 2 for x in rows),
        one_ha=count("large"),
    )


def overlaps(path):
    features = json.loads(path.read_bytes())["features"]
    gs = [sh.make_valid(sh.geometry.shape(x["geometry"])) for x in features]
    keys = [x["properties"]["car"] for x in features]
    tree = sh.STRtree(gs)
    exclude = set()
    for i, j in tree.query(gs, predicate="intersects").T:
        if i < j and gs[i].intersection(gs[j]).area > 0.01 * min(
            gs[i].area, gs[j].area
        ):
            exclude.update((keys[i], keys[j]))
    return exclude


def spatial(br, env, exclude):
    pts = {x["point"]: x for x in br["points"]}
    links = defaultdict(list)
    for h in env["car_points"]:
        links[h["point"]].append(h)
    strict = {
        h["car"]
        for k, hs in links.items()
        if len(hs) == 1 and pts[k]["explicit"] and not pts[k]["uf_conflict"]
        for h in hs
    }
    water = {x["id"]: x for x in env["water"]}
    annual = defaultdict(list)
    for x in env["annual"]:
        if x["layer"] == "CAR":
            annual[x["id"]].append(x)
    require(set(annual) == {h["car"] for h in env["car_points"]}, "CAR sem série")
    rows = []
    for k, a in sorted(annual.items()):
        require(
            len(a) == 9 and {x["year"] for x in a} == set(range(2017, 2026)),
            "grade temporal incompleta",
        )
        w = water[k]
        require(
            w["permanent_ha"] is not None and w["seasonal_ha"] is not None,
            "água sem dados",
        )
        fy = {x["year"] for x in a if x["fires"] > 0}
        ly = {x["year"] for x in a if x["loss_ha"] > 0}
        rows.append(
            dict(
                car=k,
                ibge=k[3:10],
                uf=k[:2],
                ha=a[0]["ha"],
                strict=k in strict,
                overlap=k in exclude,
                fire=bool(fy),
                loss=bool(ly),
                core=any(x["interior_ha"] > 0 for x in a),
                large=any(x["loss_ha"] >= 1 for x in a),
                water=w["permanent_ha"] + w["seasonal_ha"] > 0,
                fy=len(fy),
                ly=len(ly),
                same=bool(fy & ly),
            )
        )
    tests = []
    summaries = []
    for label, group in [
        ("todos", rows),
        ("restrito", [x for x in rows if x["strict"]]),
        (
            "sem_sobreposicao_relevante",
            [x for x in rows if x["strict"] and not x["overlap"]],
        ),
    ]:
        summaries.append(dict(sample=label, **summarize(group)))
        if label == "sem_sobreposicao_relevante":
            continue
        for step in (1, 0.5):
            for field in ("loss", "core"):
                tests.append(
                    dict(
                        sample=label,
                        log2_step=step,
                        measure=field,
                        **stratify(group, step, field),
                    )
                )
    holm(tests)
    return rows, summaries, tests


def aligned(br, env, matrix):
    # Require same occurrence, block, year, unambiguous point and prior registry date.
    units = defaultdict(set)
    states = {}
    for t in matrix:
        for block in t["blocks"].split("|"):
            units[block, int(t["year"])].add(t["unit"])
        states[t["unit"], t["criterion"]] = t["status"]
    pts = {p["point"]: p for p in br["points"]}
    links = defaultdict(list)
    for h in env["car_points"]:
        links[h["point"]].append(h)
    annual = {(x["id"], x["year"]): x for x in env["annual"] if x["layer"] == "CAR"}
    result = {}
    for o in br["observations"]:
        if not o["point"] or not o["year"] or o["issue"] or "inferido" in o["method"]:
            continue
        p = pts[o["point"]]
        y = int(o["year"])
        if not p["explicit"] or p["uf_conflict"] or len(links[o["point"]]) != 1:
            continue
        h = links[o["point"]][0]
        car = h["car"]
        if not h["created"] or int(h["created"][:4]) >= y:
            continue
        us = units[o["block"], y]
        if len(us) != 1:
            continue
        u = next(iter(us))
        a = annual[car, y]
        rec = result.setdefault(
            (u, car, y),
            dict(
                unit=u,
                car=car,
                year=y,
                fire=a["fires"],
                loss_ha=a["loss_ha"],
                core_ha=a["interior_ha"],
                same_pdf=False,
                criterion_44=states[u, "4.4"],
                criterion_52=states[u, "5.2"],
                criterion_45=states[u, "4.5"],
            ),
        )
        if o["pdf"] in h["same_pdf"].split("|"):
            rec["same_pdf"] = True
    return list(result.values())


def build(root, originals):
    s, m = latest(root / "full_review/synthesis")
    b, bm = latest(root / "national")
    e, em = latest(b / "landscape")
    require(
        bm["source"] == digest(s / "manifest.json")
        and em["source"] == bm["files"]["br.json"],
        "edições incompatíveis",
    )
    matrix = read(checked(s, m, "matrix.csv"))
    blind = read(checked(s, m, "blind.csv"))
    second = root / "full_review/second_read.csv"
    require(
        digest(second) == m["inputs"]["full_review/second_read.csv"],
        "segunda leitura divergente",
    )
    br = json.loads(checked(b, bm, "br.json").read_bytes())
    env = json.loads(checked(e, em, "panel.json").read_bytes())
    checks = pages_check(matrix, read(second), br["documents"], originals)
    exclude = overlaps(checked(e, em, "car.geojson"))
    rows, summ, tests = spatial(br, env, exclude)
    pairs = aligned(br, env, matrix)
    excerpts = {(x["unit"], x["criterion"]): x for x in read(second)}
    for t in pairs:
        passage = excerpts[t["unit"], "4.4"]
        t["source_44"] = passage["sources"]
        t["passage_44"] = passage["passage"]
    distinct = {(x["car"], x["year"]): x for x in pairs}
    flags = Counter(x["match"] for x in checks)
    require(len(checks) == m["se"].get("verificacao_tecnica", 0), "fila divergente")
    report = dict(
        source=[s.name, b.name, e.name],
        code=digest(Path(__file__)),
        technical=flags,
        labels=sum(bool(x["label"].strip()) for x in blind),
        blind=len(blind),
        states=m["states"],
        samples=summ,
        fire_loss=[
            {
                k: x[k]
                for k in (
                    "year",
                    "loss_ha",
                    "core_ha",
                    "criterion_44",
                    "source_44",
                    "passage_44",
                )
            }
            for x in pairs
            if x["loss_ha"] > 0
        ],
        documents=len(br["documents"]),
        water_seasonal=sum(
            (x["seasonal_ha"] or 0) > 0
            for x in env["water"]
            if x["id"] in {v["car"] for v in rows}
        ),
        water_permanent=sum(
            (x["permanent_ha"] or 0) > 0
            for x in env["water"]
            if x["id"] in {v["car"] for v in rows}
        ),
        fire_median_ha=float(np.median([x["ha"] for x in rows if x["fire"]])),
        no_fire_median_ha=float(np.median([x["ha"] for x in rows if not x["fire"]])),
        tests=tests,
        aligned=dict(
            links=len(pairs),
            audits=len({x["unit"] for x in pairs}),
            cars=len({x["car"] for x in pairs}),
            car_years=len(distinct),
            fire=sum(x["fire"] > 0 for x in distinct.values()),
            prodes=sum(x["loss_ha"] > 0 for x in distinct.values()),
            both=sum(x["fire"] > 0 and x["loss_ha"] > 0 for x in distinct.values()),
            same_pdf=sum(x["same_pdf"] for x in pairs),
        ),
    )
    yearly = []
    for y in range(2017, 2026):
        a = [x for x in env["annual"] if x["layer"] == "CAR" and x["year"] == y]
        yearly.append(
            dict(
                year=y,
                fire_records=sum(x["fires"] for x in a),
                fire_car=sum(x["fires"] > 0 for x in a),
                loss_car=sum(x["loss_ha"] > 0 for x in a),
                both=sum(x["loss_ha"] > 0 and x["fires"] > 0 for x in a),
            )
        )
    report["annual"] = yearly
    report["significant"] = sum(x["holm"] < 0.05 for x in tests)
    report["conclusion"] = (
        "sensível à especificação"
        if 0 < report["significant"] < len(tests)
        else "consultar estimativas"
    )
    dest = root / "closing"
    dest.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp:
        stage = Path(tmp)
        for name, data in [
            ("rastreio", checks),
            ("car", rows),
            ("cenarios", summ),
            ("testes", tests),
            ("vinculos", pairs),
            ("anos", yearly),
        ]:
            if data:
                write(stage / (name + ".csv"), data, list(data[0]))
        (stage / "resultados.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf8",
        )
        mf = stage / "manifest.json"
        mf.write_text(
            json.dumps(
                dict(
                    files={p.name: digest(p) for p in stage.iterdir()},
                    source=report["source"],
                ),
                sort_keys=True,
            )
        )
        stamp = digest(mf)[:16]
        out = dest / stamp
        if not out.exists():
            stage.rename(out)
        require(digest(out / "manifest.json")[:16] == stamp, "manifesto divergente")
        for name in json.loads((out / "manifest.json").read_bytes())["files"]:
            checked(out, json.loads((out / "manifest.json").read_bytes()), name)
        (dest / "LATEST.tmp").write_text(stamp)
        (dest / "LATEST.tmp").replace(dest / "LATEST")
    return out


def active(root, edition):
    if not (root / "closing/LATEST").is_file():
        return None
    folder, m = latest(root / "closing")
    data = json.loads(checked(folder, m, "resultados.json").read_bytes())
    if (
        data["code"] != digest(Path(__file__))
        or not (root / "national/LATEST").exists()
    ):
        return None
    b, _ = latest(root / "national")
    if not (b / "landscape/LATEST").exists():
        return None
    e, _ = latest(b / "landscape")
    if data["source"] == [edition.name, b.name, e.name]:
        return data
