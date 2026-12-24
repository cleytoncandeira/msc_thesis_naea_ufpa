"""Inventário de fontes. Vínculos e repetições nunca confirmam eventos."""

import hashlib
from collections import Counter, defaultdict

from . import continuity, event_identity, nc_dashboard
from .audit_registers import link_check
from .domain import norm
from .pilot_review import mentions
from .storage import read, write


def index(rows, key):
    result = {r[key]: r for r in rows}
    if "" in result or len(result) != len(rows):
        raise ValueError("Chave vazia ou duplicada " + key)
    return result


def build(root):
    blocks = index(read(root / "registry.csv"), "block_id")
    dates = index(read(root / "audit_identity/identity.csv"), "block_id")
    docs = {b.split("#")[0]: r["pdf"] for b, r in blocks.items()}
    docs.update({r["document_id"]: r["pdf"] for r in read(root / "without_block.csv")})
    registers = index(read(root / "audit_registers/register_rows.csv"), "register_id")
    candidates = index(read(root / "audit_events/candidates.csv"), "candidate_id")
    refs = {
        (r["candidate_id"], r["indicator"]): r
        for r in read(root / "audit_events/indicators.csv")
    }
    tasks = [
        dict(x, criterion=x["criterion_id"], direct=x["passage"], page=x["marker_page"])
        for x in read(root / "results.csv")
        if x["passage"].strip() and x["possible_blank"].lower() == "false"
    ]
    extra = mentions(tasks)
    rows = []
    lookup = defaultdict(list)
    links = []

    def add(
        kind, uid, block, r, page, codes, text, action, scope, farm, signal, levels
    ):
        doc = block.split("#")[0] if block else uid.rsplit(":", 3)[0]
        org = blocks.get(block, {})
        if docs.get(doc) != r["pdf"] or (block and org.get("pdf") != r["pdf"]):
            raise ValueError("Documento incompatível " + uid)
        wording = hashlib.sha256(norm(text).encode()).hexdigest() if norm(text) else ""
        rows.append(
            {
                "source": kind,
                "source_id": uid,
                "document_id": doc,
                "pdf": r["pdf"],
                "page": page,
                "block_hint": block,
                "organization_hint": org.get("organization_candidate", ""),
                "identity_review": org.get("review", ""),
                "certificate_hint": org.get("certificate", ""),
                "date_hint": dates.get(block, {}).get("date", ""),
                "farm_hint": farm,
                "scope_hint": scope,
                "indicators": codes,
                "signal": signal,
                "levels": levels,
                "finding": text,
                "action_or_evidence": action,
                "closure": "revisar",
                "text_id": wording,
            }
        )

    for uid, r in registers.items():
        block = r["preceding_block_hint"]
        if block and block.split("#")[0] != uid.rsplit(":", 3)[0]:
            raise ValueError("Bloco de outro documento")
        add(
            "table",
            uid,
            block,
            r,
            r["page"],
            r["indicators"],
            r["description"],
            r["action_or_evidence"],
            r["scope_hint"],
            r["farm_heading_hint"],
            "register",
            r["level_terms"],
        )
        if block:
            for code in set(r["indicators"].split()):
                lookup[block, code].append(r)

    def connect(uid, block, code, ref, group):
        for reg in lookup[block, code]:
            check = link_check(reg, group, ref) if ref else "revisar_escopo"
            links.append(
                {
                    "source_id": uid,
                    "indicator": code,
                    "register_id": reg["register_id"],
                    "check": check,
                    "status": "unverified",
                }
            )

    for uid, r in candidates.items():
        add(
            "narrative",
            uid,
            r["block_id"],
            r,
            r["marker_page"],
            r["indicators"],
            r["segment"],
            "",
            "",
            r["farm_hints"],
            r["signal"],
            "",
        )
    for (uid, code), ref in refs.items():
        c = candidates[uid]
        connect(uid, c["block_id"], code, ref, c["group_standard_hint"] == "True")
    offsets = Counter()
    for r in extra:
        position = r["block_id"], r["criterion"]
        offsets[position] += 1
        j = offsets[position]
        uid = f"{r['block_id']}:{r['criterion']}:{j}"
        add(
            "mention",
            uid,
            r["block_id"],
            r,
            r["page"],
            r["indicator"],
            r["finding"],
            r["correction"],
            "",
            "",
            r["linkage"],
            "",
        )
        if r["indicator"]:
            connect(uid, r["block_id"], r["indicator"], None, None)
    index(rows, "source_id")
    repetitions = defaultdict(set)
    counts = Counter()
    linked = defaultdict(set)
    for x in links:
        linked[x["source_id"]].add(x["register_id"])
        linked[x["register_id"]].add(x["source_id"])
    for r in rows:
        counts[r["document_id"], r["source"]] += 1
        if r["text_id"]:
            repetitions[r["text_id"]].add(r["document_id"])
    for r in rows:
        r["documents_same_text"] = len(repetitions[r["text_id"]])
        r["candidate_links"] = len(linked[r["source_id"]])
    coverage = [
        {
            "document_id": d,
            "pdf": pdf,
            "table_rows": counts[d, "table"],
            "narrative_candidates": counts[d, "narrative"],
            "mentions": counts[d, "mention"],
        }
        for d, pdf in sorted(docs.items())
    ]
    out = root / "nc_history"
    out.mkdir(exist_ok=True)
    write(
        out / "sources.csv",
        rows,
        list(rows[0])
        if rows
        else [
            "source",
            "source_id",
            "document_id",
            "pdf",
            "page",
            "block_hint",
            "organization_hint",
            "identity_review",
            "certificate_hint",
            "date_hint",
            "farm_hint",
            "scope_hint",
            "indicators",
            "signal",
            "levels",
            "finding",
            "action_or_evidence",
            "closure",
            "text_id",
            "documents_same_text",
            "candidate_links",
        ],
    )
    write(
        out / "links.csv",
        links,
        ["source_id", "indicator", "register_id", "check", "status"],
    )
    write(
        out / "coverage.csv",
        coverage,
        ["document_id", "pdf", "table_rows", "narrative_candidates", "mentions"],
    )
    groups = defaultdict(list)
    for r in rows:
        if r["source"] == "table" and r["text_id"]:
            groups[r["text_id"]].append(r)
    repeated = []
    for digest, group in sorted(groups.items()):
        if len(group) < 2:
            continue

        def values(field, group=group):
            return " | ".join(sorted({x[field] for x in group if x[field]}))

        def comparable(field, group=group):
            return (
                all(x[field] for x in group)
                and len({norm(x[field]) for x in group}) == 1
            )

        same = (
            all(
                comparable(k)
                for k in ["farm_hint", "date_hint", "indicators", "scope_hint"]
            )
            and group[0]["scope_hint"] != "unknown"
        )
        repeated.append(
            {
                "text_id": digest,
                "table_rows": len(group),
                "documents": len({x["document_id"] for x in group}),
                "same_context_hint": same,
                "indicators": values("indicators"),
                "farms": values("farm_hint"),
                "dates": values("date_hint"),
                "pdfs": values("pdf"),
                "finding_example": group[0]["finding"],
            }
        )
    write(
        out / "repetitions.csv",
        repeated,
        [
            "text_id",
            "table_rows",
            "documents",
            "same_context_hint",
            "indicators",
            "farms",
            "dates",
            "pdfs",
            "finding_example",
        ],
    )
    event_identity.export(out,rows)
    continuity.export(out,registers)
    nc_dashboard.render(out)
    return out
