"""Reconcile every expected position before publishing a run."""

import json
import re
import zipfile
from collections import Counter, defaultdict

from .domain import codes, norm
from .spatial import spatial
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


def templates(contexts):
    # Exact title learned from at least two distinct PDFs with a recognized response.
    support = defaultdict(set)
    for (block, c), ctx in contexts.items():
        lines = ctx["raw_context"].splitlines()
        if ctx["layout"] != "heading" or not ctx["evidence_candidate"]:
            continue
        for i in range(1, min(5, len(lines))):
            if " ".join(lines[i:]) == ctx["evidence_candidate"]:
                title = norm(" ".join(lines[:i]))
                if len(title) >= 45 and title.endswith("."):
                    support[c, title].add(block.split("#")[0])
                break
    return support


def recover(ctx, support):
    if ctx["layout"] != "heading" or ctx["boundary"] == "page_limit":
        return "", ""
    lines = ctx["raw_context"].splitlines()
    matches = {}
    for i, line in enumerate(lines[1:], 1):
        if re.match(
            r"^(?:cumplimiento(?:[: ]+|$)|de acordo com (?:a )?entrevista|atraves de entrevista|verificado (?:atraves|por meio)|se verific|evidenciad|constatou-se|verificou-se)",
            norm(line),
        ):
            matches[i] = "abertura"
        if i <= 4:
            title = norm(" ".join(lines[:i]))
            donors = support.get((ctx.get("criterion_id"), title), set()) - {
                ctx.get("block_id", "").split("#")[0]
            }
            if len(donors) >= 2:
                matches.setdefault(i, "titulo_repetido")
    if not matches:
        return "", ""
    start = min(matches)
    body = [
        line
        for line in lines[start:]
        if not re.match(
            r"^(?:relatorio resumo publico$|gc form it |auditoria rtrs +aprovado em)",
            norm(line),
        )
    ]
    for j, line in enumerate(body):
        if re.match(
            r"^(?:criterio \d|principio \d|anexo\b|emitio reviso|form (?:reg|it)|pagina \d|pag\. \d)",
            norm(line),
        ):
            body = body[:j]
            break
    value = " ".join(body)
    if len(value) < 25 or not re.search("[a-z]", norm(value)):
        return "", ""
    return matches[start], value


def scope(cover, checklist):
    text = norm(cover)
    corn = "milho responsavel" in text
    soy = "soja responsavel" in text
    if corn and not soy:
        return "milho"
    if soy and not corn and checklist:
        return "soja_remete_a_checklists"
    return "revisar"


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
    covers = {}
    checklist = {}
    with (root / "pages.jsonl").open(encoding="utf-8-sig") as f:
        for p in map(json.loads, f):
            k = p["document_id"], p["page_number"]
            if k[0] not in covered:
                if k[1] == 1:
                    covers[k[0]] = p["text"]
                if "checklists das fazendas auditadas contemplam" in norm(p["text"]):
                    checklist.setdefault(k[0], k[1])
            if k in pages:
                raise ValueError("Página duplicada")
            pages[k] = p.get("extraction_method", "unknown")
    with zipfile.ZipFile(root / "rtrs_tables.zip") as z, z.open("tables.jsonl") as f:
        needed = {
            (r["block_id"].split("#")[0], int(r["marker_page"]))
            for r in evidence.values()
            if not r["candidate"].strip()
        }
        geometry = {
            (p["document_id"], p["page"]): p
            for p in map(json.loads, f)
            if (p["document_id"], p["page"]) in needed
        }
    documents = {d for d, n in pages}
    if covered - documents:
        raise ValueError("Bloco sem documento")
    names = {x["document_id"]: x["pdf"] for x in read(root / "audit_blocks/review.csv")}
    registers = Counter(
        x["register_id"].split(":")[1]
        for x in read(root / "audit_registers/register_rows.csv")
    )
    outside = [
        dict(
            document_id=d,
            pdf=names.get(d, ""),
            scope=scope(covers.get(d, ""), d in checklist),
            checklist_page=checklist.get(d, ""),
            register_rows=registers[d.split(":")[-1]],
            cover=covers.get(d, ""),
        )
        for d in sorted(documents - covered)
    ]
    write(
        root / "without_block.csv",
        outside,
        "document_id pdf scope checklist_page register_rows cover".split(),
    )
    support = templates(contexts)
    gaps = []
    for k, r in evidence.items():
        if r["candidate"].strip():
            continue
        ctx = contexts[k]
        pk = r["block_id"].split("#")[0], int(r["marker_page"])
        rule, value = recover(ctx, support)
        box = []
        if not value and r["method"] == "missing":
            rule, value, box = spatial(ctx, geometry[pk])
        gaps.append(
            dict(
                pdf=r["pdf"],
                block_id=k[0],
                criterion_id=k[1],
                page=pk[1],
                line=r["marker_line"],
                reading=pages[pk],
                layout=ctx["layout"],
                tables=len(geometry[pk]["tables"]),
                reason=reason(r["method"], ctx["layout"], len(geometry[pk]["tables"])),
                boundary=ctx["boundary"],
                rule=rule,
                bbox=json.dumps(box),
                suggestion_unvalidated=value,
                raw_context=ctx["raw_context"],
            )
        )
    write(
        root / "gaps.csv",
        gaps,
        "pdf block_id criterion_id page line reading layout tables reason boundary rule bbox suggestion_unvalidated raw_context".split(),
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
        by_rule=Counter(x["rule"] or "pendente" for x in gaps),
        by_reason=Counter(x["reason"] for x in gaps),
        by_reading=Counter(x["reading"] for x in gaps),
    )
    (root / "quality.json").write_text(json.dumps(stats, indent=2), encoding="utf8")
