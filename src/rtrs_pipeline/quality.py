"""Reconcile every expected position before publishing a run."""

import json
import re
import zipfile
from collections import Counter

from .domain import codes, norm
from .storage import read, write


def index(rows):
    result = {}
    for row in rows:
        key = row["block_id"], row["criterion_id"]
        if key in result:
            raise ValueError(f"Posição duplicada {key}")
        result[key] = row
    return result


def reason(method, layout, has_table):
    if method == "placeholder":
        return "sem_letras"
    if method == "ambiguous":
        return "multiplas_celulas"
    if method != "missing":
        raise ValueError(f"Método inesperado {method}")
    if layout == "heading":
        return "titulo_sem_resposta_isolada"
    return "sem_correspondencia" if has_table else "sem_tabela_detectada"


def suggestion(ctx):
    if ctx["layout"] != "heading" or ctx["boundary"] == "page_limit":
        return ""
    lines = ctx["raw_context"].splitlines()[1:]
    for i, line in enumerate(lines):
        if re.match(
            r"^(?:cumplimiento[: ]+se verific|de acordo com (?:a )?entrevista|atraves de entrevista|verificado (?:atraves|por meio)|se verific|evidenciad|constatou-se|verificou-se)",
            norm(line),
        ):
            return " ".join(lines[i:])
    return ""


def main(root):
    blocks = read(root / "audit_blocks/blocks.csv")
    covered = {r["document_id"] for r in blocks}
    expected = {(b["block_id"], c) for b in blocks for c in codes}
    evidence = index(read(root / "audit_cells/evidence.csv"))
    contexts = index(read(root / "audit_evidence/contexts.csv"))
    if (
        len(expected) != len(blocks) * len(codes)
        or expected != evidence.keys()
        or expected != contexts.keys()
    ):
        raise ValueError("Divergência entre blocos, contextos e evidências")
    pages = {}
    with (root / "pages.jsonl").open(encoding="utf-8-sig") as f:
        for p in map(json.loads, f):
            k = p["document_id"], p["page_number"]
            if k in pages:
                raise ValueError("Página duplicada")
            pages[k] = p.get("extraction_method", "unknown")
    with zipfile.ZipFile(root / "rtrs_tables.zip") as z, z.open("tables.jsonl") as f:
        tables = {
            (p["document_id"], p["page"]): len(p["tables"]) for p in map(json.loads, f)
        }
    documents = {d for d, n in pages}
    if covered - documents:
        raise ValueError("Bloco sem documento")
    gaps = []
    for k, r in evidence.items():
        if r["candidate"].strip():
            continue
        ctx = contexts[k]
        pk = r["block_id"].split("#")[0], int(r["marker_page"])
        gaps.append(
            dict(
                pdf=r["pdf"],
                block_id=k[0],
                criterion_id=k[1],
                page=pk[1],
                line=r["marker_line"],
                reading=pages[pk],
                layout=ctx["layout"],
                tables=tables[pk],
                reason=reason(r["method"], ctx["layout"], tables[pk]),
                boundary=ctx["boundary"],
                suggestion_unvalidated=suggestion(ctx),
                raw_context=ctx["raw_context"],
            )
        )
    write(
        root / "gaps.csv",
        gaps,
        "pdf block_id criterion_id page line reading layout tables reason boundary suggestion_unvalidated raw_context".split(),
    )
    stats = dict(
        documents=len(documents),
        without_block=sorted(documents - covered),
        blocks=len(blocks),
        positions=len(expected),
        with_candidate=len(expected) - len(gaps),
        gaps=len(gaps),
        affected_documents=len({x["block_id"].split("#")[0] for x in gaps}),
        suggestions=sum(bool(x["suggestion_unvalidated"]) for x in gaps),
        by_reason=Counter(x["reason"] for x in gaps),
        by_reading=Counter(x["reading"] for x in gaps),
    )
    (root / "quality.json").write_text(json.dumps(stats, indent=2), encoding="utf8")
