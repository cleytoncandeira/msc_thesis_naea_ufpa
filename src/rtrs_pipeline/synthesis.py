"""One bounded pass, stored independently of the documentary scoreboard."""

import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import fitz

from .analytics import balance
from .evidence_rules import audit_type, compile_bank, reason, reference, scan
from .full_review import catalog
from .page_verify import compact, locate
from .review_runtime import Journal, guard, stream
from .storage import read, write


def require(ok, detail):
    if not ok:
        raise ValueError("Síntese interrompida · " + detail)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(folder, name, rows):
    write(folder / (name + ".csv"), rows, list(rows[0]))


def check_scores(rows, scores):
    groups = defaultdict(Counter)
    for x in rows:
        require(x["revised"] in ("C", "NC", "SE", "NA"), "classe desconhecida")
        for y in ("Total", x["year"]):
            for k in ("Todos", x["criterion"]):
                groups[y, k][x["revised"]] += 1
    require(len(groups) == len(scores), "agregados incompletos")
    for x in scores:
        g = groups.pop((x["year"], x["criterion"]))
        require(
            all(g[k] == int(x[k]) for k in ("C", "NC", "SE", "NA"))
            and (str(balance(g)["score"]) if balance(g)["score"] is not None else "")
            == x["conservative"],
            "escore divergente",
        )


def needs_rebuild(out):
    return not all(
        (out / name).is_file() for name in ("second_read.csv", "second_scores.csv")
    )


def baseline(out, folder, originals, rebuild):
    if rebuild:
        from . import second_read

        print(
            "Segunda leitura incompleta · recalculando a base documental sem Ollama. Piloto preservado.",
            flush=True,
        )
        guard()
        rows, _ = second_read.prepare(out, originals)
        require(bool(rows), "base documental vazia")
        save(folder, "second_read", rows)
        save(folder, "second_scores", second_read.score_rows(rows))
    path = folder if rebuild else out
    rows = read(path / "second_read.csv")
    check_scores(rows, read(path / "second_scores.csv"))
    return rows


def sources(out, rebuild):
    files = [
        out / (s + ".csv")
        for s in (
            "semantic",
            "versions",
            "units",
            "unit_criteria",
            "component_review",
            "identity_coverage",
            "event_links",
            "action_history",
            "documentary",
        )
    ]
    files.extend([out.parent / "profiles.csv", out.parent / "audit_blocks/blocks.csv"])
    if rebuild:
        files.extend(
            out.parent / "nc_history" / name
            for name in ("sources.csv", "event_sources.csv")
        )
    else:
        files.extend(out / name for name in ("second_read.csv", "second_scores.csv"))
    missing = [str(p.relative_to(out.parent)) for p in files if not p.is_file()]
    if missing:
        raise SystemExit(
            "Edição incompleta. Faltam "
            + ", ".join(missing)
            + ". Execute pipeline.py --all sem --review-model antes da síntese."
        )
    base = Path(__file__).parent
    if rebuild:
        files.extend(
            base / name
            for name in ("second_read.py", "analytics.py", "semantic_review.py")
        )
    files.extend(
        [
            base / x
            for x in (
                "topics.csv",
                "questions.csv",
                "evidence_rules.py",
                "synthesis.py",
                "evidence_review.py",
                "conditions.py",
                "page_verify.py",
                "domain.py",
                "synthesis.html",
            )
        ]
    )
    return {
        str(p.relative_to(out.parent))
        if p.is_relative_to(out.parent)
        else "code/" + p.name: digest(p)
        for p in files
    }


def compare(reports, details, folder):
    rows = []
    for r in reports:
        ref, n = reference(r, reports)
        r.update(
            peers=n,
            benchmark=ref["block_id"] if ref else "",
            benchmark_pdf=ref["pdfs"] if ref else "",
            benchmark_direct=ref["direct"] if ref else "",
            gap=ref["direct"] - r["direct"] if ref else "",
        )
        if not ref:
            continue
        for key, quote in details[ref["block_id"]].items():
            if key not in details[r["block_id"]]:
                rows.append(
                    {
                        "block_id": r["block_id"],
                        "benchmark": ref["block_id"],
                        "pdf": ref["pdfs"],
                        "indicator": key[0],
                        "element": key[1],
                        "page": quote[0],
                        "example": quote[1],
                    }
                )
    write(
        folder / "examples.csv",
        rows,
        ["block_id", "benchmark", "pdf", "indicator", "element", "page", "example"],
    )
    save(folder, "benchmarks", reports)


def search(root, folder, originals, log, rows):
    out = root / "full_review"
    topics = catalog()
    bank = compile_bank(topics)
    blocks = defaultdict(dict)
    for x in stream(out / "semantic.csv"):
        if x["route"] == "screen":
            block = blocks[x["block_id"]]
            require(x["criterion_id"] not in block, "critério duplicado")
            block[x["criterion_id"]] = x
    versions = {
        x["block_id"]: x for x in read(out / "versions.csv") if x["route"] == "screen"
    }
    require(set(blocks) == set(versions), "blocos elegíveis incompatíveis")
    dates = {
        x["block_id"]: int(x["start_page"])
        for x in read(root / "audit_blocks/blocks.csv")
    }
    profiles = {x["block_id"]: x for x in read(root / "profiles.csv")}
    units = {x["unit"]: x for x in read(out / "units.csv")}
    mapping = {}
    unitkeys = {}
    for x in read(out / "unit_criteria.csv"):
        pair = x["unit"], x["criterion"]
        require(pair not in unitkeys, "posição duplicada")
        unitkeys[pair] = x["blocks"].split("|")
        for b in unitkeys[pair]:
            require(
                b in blocks
                and mapping.setdefault(b, x["unit"]) == x["unit"]
                and versions[b]["version"] == x["version"],
                "vínculo inválido",
            )
    require(set(mapping.values()) == set(units), "auditorias divergentes")
    grouped = defaultdict(list)
    for b in blocks:
        grouped[b.split("#")[0]].append(b)
    paths = locate(originals, set(grouped))
    require(paths.keys() == grouped.keys(), "PDF ausente ou alterado")
    reports = []
    details = defaultdict(dict)
    metrics = defaultdict(lambda: defaultdict(set))
    counts = Counter()
    routes = Counter()
    expected = set()
    for x in stream(out / "component_review.csv"):
        key = x["block_id"], x["indicator"], x["condition"]
        require(
            key not in expected and versions[key[0]]["version"] == x["version"],
            "elemento duplicado ou versão incompatível",
        )
        expected.add(key)
    fields = [
        "block_id",
        "pdf",
        "version",
        "criterion",
        "indicator",
        "element",
        "question",
        "route",
        "tension",
        "references",
    ]
    import io

    with (
        (folder / "elements.csv.gz").open("wb") as raw,
        gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, compresslevel=2, mtime=0
        ) as zipped,
        io.TextIOWrapper(zipped, encoding="utf8", newline="") as f,
    ):
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for j, (uid, ids) in enumerate(sorted(grouped.items()), 1):
            guard()
            with fitz.open(paths[uid]) as doc:
                pages = [p.get_text() for p in doc]
            plain = [compact(p) for p in pages]
            for b in sorted(ids):
                v = versions[b]
                ver = v["version"]
                block = blocks[b]
                require(
                    len(block) == 28
                    and all(
                        x["version"] == ver and x["pdf"] == v["pdf"]
                        for x in block.values()
                    ),
                    "versão ou bloco incompleto",
                )
                kind, page, heading = audit_type(pages, int(v["start"]), dates[b])
                verified = sum(
                    bool(x["passage"].strip())
                    and len(compact(x["passage"])) >= 20
                    and compact(x["passage"])
                    in "".join(
                        plain[
                            max(0, int(x["marker_page"] or 0) - 1) : int(
                                x["marker_page"] or 0
                            )
                            + 1
                        ]
                    )
                    and bool(x["marker_page"])
                    for x in block.values()
                )
                counts["blocks"] += 1
                counts["blocks_" + ver] += 1
                seen = set()
                num = Counter()
                for k, i, name, q, d, c, t in scan(block, plain, bank[ver]):
                    expected.remove((b, i, name))
                    seen.add(i)
                    key = i, name
                    route = (
                        "ambos"
                        if d and c
                        else "direto"
                        if d
                        else "cruzado"
                        if c
                        else "sem_pista"
                    )
                    hits = [(a, p, s, sig) for a, p, s, _, sig in d + c]
                    writer.writerow(
                        {
                            "block_id": b,
                            "pdf": v["pdf"],
                            "version": ver,
                            "criterion": k,
                            "indicator": i,
                            "element": name,
                            "question": q,
                            "route": route,
                            "tension": int(t),
                            "references": json.dumps(hits, ensure_ascii=False),
                        }
                    )
                    routes[route] += 1
                    flags = {
                        "total": True,
                        "direct": d,
                        "cross": c,
                        "located": d or c,
                        "tension": t,
                        "inter": any(r[0][0] != k[0] for r in c),
                    }
                    for label, yes in flags.items():
                        if yes:
                            num[label] += 1
                            if b in mapping:
                                metrics[b, k][label].add(key)
                    if d and b in mapping:
                        details[b][key] = d[0][1:3]
                counts["positions"] += len(seen)
                if b in mapping:
                    u = units[mapping[b]]
                    reports.append(
                        {
                            "block_id": b,
                            "pdfs": v["pdf"],
                            "unit": u["unit"],
                            "org_key": u["org_key"],
                            "certificate": u["certificate"],
                            "year": u["year"],
                            "version": ver,
                            "kind": kind,
                            "type_page": page,
                            "heading": heading,
                            "verified": verified,
                            "total": num["total"],
                            "direct": num["direct"],
                            "located": num["located"],
                            "cross": num["cross"],
                            "inter": num["inter"],
                            "tension": num["tension"],
                        }
                    )
            if j % 40 == 0:
                log("pdfs", done=j, total=len(grouped))
    require(not expected, "componentes faltantes")
    require(
        counts["positions"]
        == sum(
            counts["blocks_" + v] * n
            for v, n in Counter(t["version"] for t in topics).items()
        ),
        "inventário incompleto",
    )
    compare(reports, details, folder)
    require(len(rows) == len(unitkeys) == 28 * len(units), "matriz incompleta")
    base = {(x["unit"], x["criterion"]): x for x in read(out / "documentary.csv")}
    result = []
    for r in rows:
        k = r["criterion"]
        pair = r["unit"], k
        require(
            all(
                base[pair][a] == r[a]
                for a in ("year", "version", "status", "passage", "sources", "findings")
            ),
            "edições incompatíveis",
        )
        bs = unitkeys.pop(pair)
        m = {
            field: len(set().union(*(metrics[b, k][field] for b in bs)))
            for field in ("total", "direct", "cross", "located", "inter", "tension")
        }
        require(m["total"] > 0, "posição sem perguntas")
        result.append(
            dict(
                unit=r["unit"],
                year=r["year"],
                name=r["name"],
                version=r["version"],
                criterion=k,
                status=r["revised"],
                reason=reason(r, m),
                basis=r["basis"],
                **m,
                blank=int(any(profiles[b]["possible_blank"] == "True" for b in bs)),
                sources=r["sources"],
                blocks="|".join(bs),
                events=r["event_ids"],
            )
        )
    save(folder, "matrix", result)
    return (
        result,
        reports,
        {
            "counts": counts,
            "components": routes,
            "types": Counter(x["kind"] for x in reports),
            "compared": sum(bool(x["benchmark"]) for x in reports),
            "states": Counter(x["status"] for x in result),
            "se": Counter(x["reason"] for x in result if x["status"] == "SE"),
            "accuracy": "not_measured",
        },
    )


def build(root, originals, adjudication=None):
    out = root / "full_review"
    if not out.is_dir():
        raise SystemExit(
            "Edição sem full_review. Execute pipeline.py --all sem --review-model primeiro."
        )
    with Journal(out) as log, TemporaryDirectory(dir=out) as tmp:
        folder = Path(tmp)
        rebuild = needs_rebuild(out)
        inputs = sources(out, rebuild)
        rows = baseline(out, folder, originals, rebuild)
        log("baseline", rebuilt=rebuild, rows=len(rows))
        result, reports, meta = search(root, folder, originals, log, rows)
        meta["baseline"] = "rebuilt_offline" if rebuild else "existing"
        annexes(out, folder, result, meta, adjudication, rows)
        page = "Sintese_RTRS.html"
        template = Path(__file__).with_name("synthesis.html").read_text(encoding="utf8")
        index, quotes = panel_data(folder, reports)
        payload = json.dumps(
            [meta, result, reports, index, quotes],
            ensure_ascii=False,
            separators=(",", ":"),
        ).replace("<", "\\u003c")
        (folder / page).write_text(
            template.replace("/*DATA*/", payload), encoding="utf8"
        )
        require(inputs == sources(out, rebuild), "entradas alteradas")
        print(json.dumps(meta, ensure_ascii=False))
        meta["inputs"] = inputs
        meta["files"] = {p.name: digest(p) for p in sorted(folder.iterdir())}
        (folder / "manifest.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf8"
        )
        dest = out / "synthesis" / digest(folder / "manifest.json")[:16]
        dest.parent.mkdir(exist_ok=True)
        if dest.exists():
            require(
                digest(dest / "manifest.json") == digest(folder / "manifest.json")
                and all(digest(dest / name) == v for name, v in meta["files"].items()),
                "edição existente alterada",
            )
        else:
            folder.rename(dest)
        pointer = dest.parent / "LATEST.tmp"
        pointer.write_text(dest.name, encoding="utf8")
        pointer.replace(dest.parent / "LATEST")
        return dest / page


def evaluation(predictions, labels):
    require(len(labels) > 0, "referência vazia")
    counts = Counter()
    for x in labels:
        require(
            x["label"] in ["SE", "C", "NC", "NA"]
            and x["reviewer"].strip()
            and x["basis"].strip(),
            "referência sem classe, justificativa ou revisor",
        )
        counts[predictions[x["item"]], x["label"]] += 1
    n = len(labels)
    by_class = {}
    expected = 0
    correct = 0
    for k in ("C", "NC", "SE", "NA"):
        a = sum(v for (p, _), v in counts.items() if p == k)
        b = sum(v for (_, t), v in counts.items() if t == k)
        tp = counts[k, k]
        expected += a * b
        correct += tp
        by_class[k] = {
            "n": b,
            "precision": tp / a if a else None,
            "recall": tp / b if b else None,
            "f1": 2 * tp / (a + b) if a + b else None,
        }
    return {
        "n": n,
        "by_class": by_class,
        "accuracy": correct / n,
        "kappa": (correct * n - expected) / (n * n - expected)
        if n * n != expected
        else None,
        "macro_f1": sum(x["f1"] for x in by_class.values()) / 4
        if all(x["n"] for x in by_class.values())
        else None,
    }


def annexes(out, folder, result, meta, adjudication, rows):
    # Candidate identity is never a key. Preserve group and subcontractor distinctions.
    identities = read(out / "identity_coverage.csv")
    links = {x["event_id"]: x for x in read(out / "event_links.csv")}
    events = {x["event_id"]: x for x in read(out / "action_history.csv")}
    require(
        len({x["source_id"] for x in identities}) == len(identities), "fonte repetida"
    )
    for r in identities:
        e = events.get(r["event_id"], {})
        link = links.get(r["event_id"], {})
        r.update(
            stratum=link.get("stratum", ""),
            observation=link.get("observation", ""),
            indicators=e.get("indicators", ""),
            year=e.get("year", ""),
            response=e.get("response", ""),
            resolution=e.get("resolution", ""),
        )
    save(folder, "trace", identities)
    meta["identity"] = Counter(x["route"] for x in identities)
    meta["inter_positions"] = sum(bool(x["inter"]) for x in result)
    meta["tension_positions"] = sum(bool(x["tension"]) for x in result)
    meta["only_cross_inter"] = sum(
        bool(x["inter"]) and x["reason"] == "somente_cruzada" for x in result
    )
    # Class-blind selection of whole audits, stratified by standard, no labels shown.
    by_version = defaultdict(set)
    for x in result:
        by_version[x["version"]].add(x["unit"])
    selected = set()
    for units in by_version.values():
        selected.update(
            sorted(
                units, key=lambda u: hashlib.sha256(("blind1" + u).encode()).digest()
            )[: max(1, (len(units) + 9) // 10)]
        )
    sample = []
    pred = {}
    for r in rows:
        if r["unit"] not in selected:
            continue
        key = hashlib.sha256(
            json.dumps(
                [
                    r[k]
                    for k in (
                        "unit",
                        "version",
                        "criterion",
                        "year",
                        "passage",
                        "findings",
                        "sources",
                    )
                ]
            ).encode()
        ).hexdigest()
        pred[key] = r["revised"]
        sample.append(
            {
                "item": key,
                "version": r["version"],
                "criterion": r["criterion"],
                "year": r["year"],
                "sources": r["sources"],
                "passage": r["passage"],
                "findings": r["findings"],
                "label": "",
                "reviewer": "",
                "basis": "",
            }
        )
    save(folder, "blind", sample)
    meta["blind_n"] = len(sample)
    if adjudication:
        labels = read(adjudication)
        require(
            len(labels) == len(pred) and {x["item"] for x in labels} == set(pred),
            "referência incompatível",
        )
        meta["reference_hash"] = digest(adjudication)
        meta["evaluation"] = evaluation(pred, labels)
        meta["accuracy"] = "sample_only"


def panel_data(folder, reports):
    index = {r["block_id"]: defaultdict(list) for r in reports}
    quotes = {}
    with gzip.open(folder / "elements.csv.gz", "rt", encoding="utf8", newline="") as f:
        for x in csv.DictReader(f):
            b = x["block_id"]
            if b not in index:
                continue
            ids = [
                quotes.setdefault(tuple(t), len(quotes))
                for t in json.loads(x["references"])
            ]
            index[b][x["criterion"]].append(
                [x["indicator"], x["element"], x["question"], int(x["tension"]), ids]
            )
    return index, list(quotes)
