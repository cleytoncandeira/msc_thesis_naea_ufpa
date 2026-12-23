"""Reconcile every expected position before publishing a run."""

import json
import re
import zipfile
from collections import Counter, defaultdict

from .domain import codes, norm
from .spatial import adjacent, spatial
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


def main(root, verify_pdfs=None):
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
        if not value and r["method"] == "missing":
            rule, value, box = adjacent(ctx, geometry[pk])
            if not value:
                other = contexts.get((k[0], "4.4"), {})
                following = (
                    other.get("raw_context")
                    if other.get("marker_page") == ctx["marker_page"]
                    else None
                )
                value = bounded(ctx, following)
                if value:
                    rule = "limite_textual"
        if (
            not value
            and r["method"] == "missing"
            and ctx["layout"] == "overlapping_context"
        ):
            rule, value, box = dated(ctx, geometry[pk])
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
    unresolved = {
        (x["block_id"], x["criterion_id"])
        for x in gaps
        if not x["suggestion_unvalidated"]
    }
    sources = read(root / "audit_cells/sources.csv")
    residual = [
        r
        for r in sources
        if (r["block_id"], r["criterion_id"]) in unresolved and r["role"] == "match"
    ]
    write(
        root / "residual_cells.csv",
        residual,
        "block_id pdf criterion_id marker_page marker_line role page table row column bbox value left last".split(),
    )
    zeros = zero_only(residual)
    if verify_pdfs is not None:
        verify_cells(
            verify_pdfs,
            [r for r in residual if (r["block_id"], r["criterion_id"]) in zeros],
        )
    pending = [
        dict(
            x,
            disposition="somente_zero"
            if (x["block_id"], x["criterion_id"]) in zeros
            else "revisar_leitura",
        )
        for x in gaps
        if not x["suggestion_unvalidated"]
    ]
    write(
        root / "residual_review.csv",
        pending,
        "pdf block_id criterion_id page line reading layout tables reason boundary rule bbox suggestion_unvalidated raw_context disposition".split(),
    )
    if len(pending) + sum(bool(x["suggestion_unvalidated"]) for x in gaps) != len(gaps):
        raise ValueError("Saldo de lacunas inválido")
    stats = dict(
        without_suggestion=len(pending),
        only_zero=len(zeros),
        verified_zero_positions=len(zeros) if verify_pdfs is not None else None,
        accounted_pct=round(
            100 * (len(expected) - len(pending) + len(zeros)) / len(expected), 4
        )
        if expected
        else None,
        potential_pct=round(100 * (1 - len(pending) / len(expected)), 4)
        if expected
        else None,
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


def bounded(ctx, following=None):
    c = ctx["criterion_id"]
    lines = ctx["raw_context"].splitlines()
    if not lines:
        return ""
    first = norm(lines[0])
    if following is not None and c == "4.3" and "(criterio 4.4)" in norm(following):
        lines += following.splitlines()
    if c in ("4.3", "4.4") and any(
        norm(l).startswith("criterio " + c + ":") for l in lines
    ):
        markers = [
            i
            for i, s in enumerate(lines)
            if re.match(r"^criterio " + re.escape(c) + r":", norm(s))
        ]
        if len(markers) != 1:
            return ""
        lines = lines[markers[0] + 1 :]
        end = next(
            (i for i, s in enumerate(lines) if re.match(r"^criterio \d", norm(s))),
            len(lines),
        )
        lines = lines[:end]
        starts = [i for i, s in enumerate(lines) if norm(s).startswith("cumplimiento ")]
        if len(starts) == 1:
            return " ".join(lines[starts[0] :])
        return ""
    if not re.match("^criterio " + re.escape(c) + r"[: ]", first):
        return ""
    ends = {
        "5.11": r"(doencas|enfermedades)\.?$",
        "3.2": r"evitados ou resolvidos\.$",
        "3.3": r"usuarios tradicionais das terras\.$",
        "2.2": r"direitos e deveres\?$",
    }
    if c in ends and len(lines) > 1 and re.search(ends[c], norm(lines[1])):
        lines = lines[2:]
    elif len(lines) > 1 and norm(lines[1]).startswith("evidencia "):
        lines = lines[1:]
    else:
        return ""
    result = []
    for line in lines:
        if re.match(
            r"^(relatorio resumo publico$|gc form it |auditoria rtrs aprovado em)",
            norm(line),
        ):
            continue
        if re.match(
            r"^(?:requisitos (?:gerais )?d[ae] cadeia|1\.1\b|1\.5\. resumen|fecha de proxima|sgs services|pag(?:ina)?\b|relatorio resumo|gc form|auditoria rtrs|principio \d|criterio \d|anexo|\d+\. decis)",
            norm(line),
        ):
            break
        result.append(line)
    text = " ".join(result)
    if len(text) < 22 or re.search(r"cadeia de custodia|\b[1-5]\.\d+ - ", norm(text)):
        return ""
    return text


def dated(ctx, page):
    code = re.escape(ctx["criterion_id"])
    marker = r"(?m)^" + code + r"(?=[ \t]|$)"
    date = r"(?im)^auditoria +[a-zç]+ +(?:de +)?20\d\d\b"
    matches = []
    for table in page["tables"]:
        for row, boxes in zip(table["rows"], table["cells"]):
            for value, box in zip(row, boxes):
                if (
                    value
                    and box
                    and re.match(date, value)
                    and re.search(marker, value)
                    and len(value) > 90
                ):
                    codes = re.findall(r"(?m)^([1-5]\.\d+)(?=[ \t]|$)", value)
                    if codes == [ctx["criterion_id"]]:
                        matches.append((value, box))
    if len(matches) == 1:
        return "celula_datada", *matches[0]
    if matches:
        return "", "", []
    text = ctx["raw_context"]
    markers = list(
        re.finditer(r"(?im)^(?:responsável +)?" + code + r"(?=[ \t]|$)", text)
    )
    if len(markers) != 1:
        return "", "", []
    starts = [m.start() for m in re.finditer(date, text)]
    nearby = [i for i in starts if abs(i - markers[0].start()) <= 160]
    if len(nearby) != 1:
        return "", "", []
    i = nearby[0]
    value = text[i : next((j for j in starts if j > i), len(text))]
    if len(value) < 80:
        return "", "", []
    return "fragmento_datado", value, []


def zero_only(rows):
    values = defaultdict(set)
    for row in rows:
        values[row["block_id"], row["criterion_id"]].add(row["value"].strip())
    return {k for k, v in values.items() if v == {"0"}}


def verify_cells(folder, rows):
    import hashlib

    import fitz

    groups = defaultdict(list)
    for row in rows:
        groups[row["pdf"]].append(row)
    for name, items in groups.items():
        if re.search(r"[\\/:]", name) or not name.lower().endswith(".pdf"):
            raise ValueError("Nome de PDF inválido")
        path = folder / name
        with path.open("rb") as f:
            digest = "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()
        with fitz.open(path) as doc:
            for r in items:
                if digest != r["block_id"].split("#")[0]:
                    raise ValueError("PDF divergente " + name)
                box = fitz.Rect(json.loads(r["bbox"]))
                n = int(r["page"])
                if not 1 <= n <= len(doc) or box.is_empty or box.is_infinite:
                    raise ValueError("Recorte inválido")
                if doc[n - 1].get_text(clip=box).strip() != "0":
                    raise ValueError(f"Zero não confirmado em {name} p. {n}")
