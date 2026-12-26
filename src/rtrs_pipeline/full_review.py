"""Version-aware documentary screening. No compliance decisions are inferred."""

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import fitz

from .domain import codes, norm
from .page_verify import locate
from .score_audit import IDS, URL
from .storage import read, write

URLS = {
    "4.0": URL,
    "3.1": "https://responsiblesoy.org/wp-content/uploads/2020/01/Brazilian-National-Interpretation-of-RTRS-Standard-for-Responsible-Soy-Production-V3-1-ENG.pdf",
}
STANDARD = re.compile(
    r"\b(?:soja responsavel|soya responsable|responsible soy(?: production)?(?: standard)?|interpretacao nacional brasileira(?: do rtrs)?)[ ._:()/-]*v(?:ersao|ersion)?[ .:_]*([1-4])[.,](\d)(?!\d)"
)
BRAZIL = re.compile(r"brasil|brazil")
FOREIGN = re.compile(
    r"interpretac\w* (?:nacional )?(?:paragua|argent|urugua)|national interpretation (?:of |for )?(?:paragua|argent|urugua)"
)


def catalog():
    with Path(__file__).with_name("topics.csv").open(encoding="utf8") as f:
        items = list(csv.DictReader(f, delimiter=";"))
    keys = {(r["version"], r["indicator"]) for r in items}
    if (
        len(keys) != len(items)
        or len(keys) != 214
        or {i for v, i in keys if v == "4.0"} != set(IDS)
    ):
        raise ValueError("Catálogo incompleto ou duplicado")
    for x in items:
        x["criterion_id"] = x["indicator"].rsplit(".", 1)[0]
        x["reference"] = URLS[x["version"]]
        if x["criterion_id"] not in codes or not x["topic"]:
            raise ValueError("Critério ou tema inválido")
        for k in ["pattern_a", "pattern_b"]:
            if re.search(x[k], ""):
                raise ValueError("Padrão vazio")
    return items


def edition(pages, prior):
    hits = []
    for n, text in pages:
        s = norm(text)
        for m in STANDARD.finditer(s):
            hits.append(
                (
                    ".".join(m.groups()),
                    f"p{n} " + s[max(0, m.start() - 55) : m.end() + 20],
                )
            )
    versions = {v for v, _ in hits}
    if prior not in {"unknown", "mixed", ""}:
        versions.add(prior)
    version = (
        "mixed"
        if prior == "mixed" or len(versions) > 1
        else next(iter(versions), "unknown")
    )
    return version, " | ".join(dict.fromkeys(s for _, s in hits))


def match(rule, text, *, allow_code=True):
    fragments = re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ0-9])", text)
    valid = []
    for t in fragments:
        s = norm(t)
        explicit = allow_code and bool(
            re.search(r"(?<![\d.])" + re.escape(rule["indicator"]) + r"(?!\d|\.\d)", s)
        )
        pair = all(re.search(rule[k], s) for k in ("pattern_a", "pattern_b"))
        if explicit or pair:
            valid.append((2 if explicit else 1, t.strip()))
    if valid:
        score, sentence = max(valid, key=lambda x: x[0])
        return ("codigo" if score == 2 else "tema"), sentence
    return ("sem_sinal" if text.strip() else "sem_trecho"), ""


def versions(root, originals):
    by_doc = defaultdict(list)
    for x in read(root / "audit_blocks/blocks.csv"):
        by_doc[x["document_id"]].append(x)
    missing = {x["document_id"]: x for x in read(root / "without_block.csv")}
    if set(missing) & set(by_doc):
        raise ValueError("Documento com e sem bloco")
    prior = {x["block_id"]: x for x in read(root / "norm_scope.csv")}
    required = set(by_doc) | set(missing)
    paths = locate(originals, required)
    if required - set(paths):
        raise ValueError(
            f"PDFs ausentes ou com hashes divergentes: {len(required - set(paths))}. Confira --verify-pdfs."
        )
    docs = []
    blocks = []
    for uid, path in sorted(paths.items()):
        with fitz.open(path) as doc:
            pages = [p.get_text() for p in doc]
        country = norm(" ".join(pages[:5]))
        br = bool(BRAZIL.search(country)) and not FOREIGN.search(country)
        start = 0
        rows = sorted(by_doc[uid], key=lambda x: int(x["start_page"]))
        docs.append(
            {
                "document_id": uid,
                "pdf": path.name,
                "pages": len(pages),
                "blocks": len(rows),
                "scope": missing[uid]["scope"] if uid in missing else "com_bloco",
                "br_hint": br,
            }
        )
        for x in rows:
            old = prior[x["block_id"]]
            end = int(x["start_page"])
            window = list(enumerate(pages[start:end], start + 1))
            v, proof = edition(window, old["version_hint"])
            local_br = br and not FOREIGN.search(norm(" ".join(t for _, t in window)))
            state = (
                "blank"
                if old["possible_blank"].lower() == "true"
                else "jurisdiction_review"
                if not local_br
                else "version_review"
                if v not in URLS
                else "screen"
            )
            blocks.append(
                {
                    "block_id": x["block_id"],
                    "pdf": x["pdf"],
                    "start": start + 1,
                    "end": end,
                    "previous": old["version_hint"],
                    "version": v,
                    "route": state,
                    "previous_sources": old["source_lines"],
                    "pdf_evidence": proof,
                }
            )
            start = int(x["last_code_page"])
    if set(prior) != {b["block_id"] for b in blocks} or len(blocks) != len(prior):
        raise ValueError("Inventário de blocos divergente")
    return docs, blocks


def build(root, originals):
    docs, blocks = versions(root, originals)
    out = root / "full_review"
    out.mkdir(exist_ok=True)
    topics = catalog()
    by_version = defaultdict(list)
    for rule in topics:
        by_version[rule["version"]].append(rule)
    original = read(root / "results.csv")
    positions = {(x["block_id"], x["criterion_id"]): x for x in original}
    expected = {(b["block_id"], c) for b in blocks for c in codes}
    if set(positions) != expected or len(positions) != len(original):
        raise ValueError("Posições faltantes ou duplicadas")
    exploratory = []
    hits = []
    route = []
    summary = Counter()
    for b in blocks:
        uid = b["block_id"]
        v = b["version"]
        for c in codes:
            x = positions[uid, c]
            route.append(
                {
                    "block_id": uid,
                    "pdf": x["pdf"],
                    "criterion": c,
                    "page": x["marker_page"],
                    "version": v,
                    "route": b["route"],
                    "origin": x["origin"],
                    "criterion_status": x["status"],
                    "has_text": bool(x["passage"].strip()),
                    "evidence_id": x["evidence_id"],
                }
            )
        if b["route"] != "screen":
            if b["route"] != "blank":
                for rule in topics:
                    x = positions[uid, rule["criterion_id"]]
                    status, quote = match(rule, x["passage"], allow_code=False)
                    exploratory.append(
                        {
                            "block_id": uid,
                            "pdf": x["pdf"],
                            "page": x["marker_page"],
                            "route": b["route"],
                            "version_hint": v,
                            "search_catalog": rule["version"],
                            "topic": rule["topic"],
                            "search_key": rule["indicator"],
                            "signal": status,
                            "quote": quote,
                            "evidence_id": x["evidence_id"],
                        }
                    )
            continue
        for rule in by_version[v]:
            x = positions[uid, rule["criterion_id"]]
            status, quote = match(rule, x["passage"])
            if quote and quote not in x["passage"]:
                raise ValueError("Citação inválida")
            hits.append(
                {
                    "block_id": uid,
                    "pdf": x["pdf"],
                    "version": v,
                    "criterion": x["criterion_id"],
                    "indicator": rule["indicator"],
                    "topic": rule["topic"],
                    "standard_page": rule["page"],
                    "page": x["marker_page"],
                    "origin": x["origin"],
                    "signal": status,
                    "quote": quote,
                    "evidence_id": x["evidence_id"],
                }
            )
            summary[v, rule["indicator"], status] += 1
    counts = []
    for rule in topics:
        row = {k: rule[k] for k in ["version", "indicator", "topic", "page"]}
        for label in ("codigo", "tema", "sem_sinal", "sem_trecho"):
            row[label] = summary[rule["version"], rule["indicator"], label]
        counts.append(row)
    for name, rows in [
        ("documents", docs),
        ("versions", blocks),
        ("topics", topics),
        ("positions", route),
        ("topic_summary", counts),
    ]:
        write(out / (name + ".csv"), rows, list(rows[0]))
    write(
        out / "signals.csv",
        hits,
        [
            "block_id",
            "pdf",
            "version",
            "criterion",
            "indicator",
            "topic",
            "standard_page",
            "page",
            "origin",
            "signal",
            "quote",
            "evidence_id",
        ],
    )
    write(
        out / "exploratory.csv",
        exploratory,
        [
            "block_id",
            "pdf",
            "page",
            "route",
            "version_hint",
            "search_catalog",
            "topic",
            "search_key",
            "signal",
            "quote",
            "evidence_id",
        ],
    )
    totals = {
        "exploratory_blocks": len({x["block_id"] for x in exploratory}),
        "exploratory_signals": Counter(x["signal"] for x in exploratory),
        "documents": len(docs),
        "pages": sum(d["pages"] for d in docs),
        "blocks": len(blocks),
        "positions": len(route),
        "routes": Counter(b["route"] for b in blocks),
        "versions": Counter(b["version"] for b in blocks),
        "screened_blocks": Counter(
            b["version"] for b in blocks if b["route"] == "screen"
        ),
        "signals": Counter(x["signal"] for x in hits),
        "indicator_positions": len(hits),
        "accuracy": "not_measured",
    }
    (out / "summary.json").write_text(json.dumps(totals, indent=2), encoding="utf8")
    return totals


def proposal(row, check):
    if row["scope"] != "production":
        return "fora_producao", ""
    if check and check["status"] != "suporte_geometrico":
        return "revisar_pagina", ""
    if row["method"] == "heading" and row["farm_candidate"]:
        if check and norm(check["candidate"]) != norm(row["farm_candidate"]):
            return "conflito", ""
        return "cabecalho", row["farm_candidate"]
    if check and check["hash_match"] == "True" and not row["farm_candidate"]:
        return "geometria", check["candidate"]
    return "revisar", ""


def finish(root, history, metrics, originals=None):
    from . import link_review, longitudinal

    out = root / "full_review"
    trace = read(history / "identity_trace.csv")
    checks = {x["source_id"]: x for x in read(history / "page_checks.csv")}
    ids = {x["source_id"] for x in trace}
    if (
        len(ids) != len(trace)
        or not checks.keys() <= ids
        or ids != {x["source_id"] for x in read(history / "event_sources.csv")}
    ):
        raise ValueError("Fontes de NC divergentes")
    for r in trace:
        r["route"], r["proposal"] = proposal(r, checks.get(r["source_id"]))
    write(out / "identity_coverage.csv", trace, list(trace[0]))
    if originals is not None:
        metrics["links"] = link_review.build(root, history, originals)
        metrics["longitudinal"] = longitudinal.build(root, history, originals)
    metrics["identity"] = Counter(x["route"] for x in trace)
    registry = {x["block_id"]: x for x in read(root / "registry.csv")}
    groups = defaultdict(Counter)
    positions = read(out / "positions.csv")
    for x in positions:
        r = registry[x["block_id"]]
        eligible = r["org_key"] and r["review"] in {
            "sem_codigo_padronizado",
            "associacao_observada",
        }
        key = (r["org_key"] if eligible else "", r["review"], x["version"], x["route"])
        groups[key][x["criterion_status"]] += 1
    rows = [
        dict(
            org_key=k,
            review=r,
            version=v,
            route=t,
            blocks=c.total() // 28,
            positions=c.total(),
            **{s: c[s] for s in ("C", "NC", "U", "NA", "SE")},
            penalty_SE=-c["SE"],
        )
        for (k, r, v, t), c in sorted(groups.items())
    ]
    write(out / "organization_coverage.csv", rows, list(rows[0]))
    metrics["organizations_candidates"] = len(
        {r["org_key"] for r in rows if r["org_key"]}
    )
    metrics["blocks_with_name_candidate"] = sum(
        r["blocks"] for r in rows if r["org_key"]
    )
    metrics["criterion_status"] = Counter(x["criterion_status"] for x in positions)
    payload = [
        metrics,
        read(out / "versions.csv"),
        read(out / "signals.csv"),
        rows,
        [x for x in positions if x["criterion_status"] == "SE"],
        read(out / "documents.csv"),
        [x for x in read(out / "exploratory.csv") if x["quote"]],
        read(out / "semantic.csv"),
        read(out / "semantic_organizations.csv"),
        read(out / "component_review.csv"),
        read(out / "evidence_pairs.csv"),
        read(out / "organization_bounds.csv"),
        read(out / "units.csv"),
        read(out / "production_nc.csv"),
        read(out / "unit_map.csv"),
        read(out / "event_review.csv") if originals is not None else [],
        read(out / "identity_exclusions.csv") if originals is not None else [],
    ]
    payload.extend(
        read(out / (name + ".csv")) if originals is not None else []
        for name in ("action_history", "repeat_candidates", "closure_mentions")
    )
    payload.extend(
        read(out / (name + ".csv")) if "diagnostics" in metrics else []
        for name in (
            "diagnostics",
            "sample_diagnostics",
            "extended_profiles",
            "event_links",
            "observations",
            "register_test",
        )
    )
    page = out / "Observatorio_Cobertura_RTRS.html"
    template = Path(__file__).with_name("coverage.html").read_text(encoding="utf8")
    page.write_text(
        template.replace(
            "/*DATA*/", json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
        ),
        encoding="utf8",
    )
    (out / "summary.json").write_text(json.dumps(metrics, indent=2), encoding="utf8")
    return page
