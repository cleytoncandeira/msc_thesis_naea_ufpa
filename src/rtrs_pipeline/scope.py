"""Track explicit section headings in reading order, including page continuations."""

import json
import re
from collections import defaultdict

from .domain import norm
from .storage import write

START = re.compile(r"^(?:[\d.]+ )?registro de nao[ -]conformidades\b")
STOP = re.compile(
    r"^(?:[\d.]+ )?(?:conclusao(?: da auditoria)?$|decisao (?:sobre|da|de)|escopo da auditoria|resumo (?:da|do)|resultado da auditoria|principio 1|anexo(?:$| [ivx]+\b)|informacoes gerais|dados da auditoria)\b"
)


def heading(lines, i):
    s = lines[i]
    if not START.match(s):
        return None
    if i + 1 < len(lines) and re.match(
        r"^(?:producao|custodia|grupal|padrao rtrs de producao|de producao|certificacao grupal|cadeia de custodia)\b",
        lines[i + 1],
    ):
        s += " " + lines[i + 1]
    labels = [
        k
        for k, w in [
            ("custody", "custodia"),
            ("group", "grupal"),
            ("production", "producao"),
        ]
        if w in s
    ]
    return (labels[0] if len(labels) == 1 else "unknown", s)


def trace(pages):
    history = {}
    active = None
    for n, text in sorted(pages.items()):
        if n - 1 not in pages:
            active = None
        lines = [norm(s) for s in text.splitlines() if norm(s)]
        if not lines:
            active = None
        bycode = defaultdict(list)
        for i, s in enumerate(lines):
            h = heading(lines, i)
            if h:
                active = (*h, n, i + 1)
                continue
            if STOP.match(s):
                active = None
            m = re.match(r"^(\d+\.\d+\.\d+(?:\.\d+)*)(?![\d.])", s)
            if m:
                bycode[m[1]].append(active)
        history[n] = bycode
    return history


def resolve(row, n, history):
    first = row["indicators"].split()[0]
    options = history.get(n, {}).get(first, [])
    if not options or None in options or len(set(options)) != 1:
        return None
    hit = options[0]
    if hit[0] == "unknown" or n - hit[2] > 12:
        return None
    return hit


def load(root, docs):
    pages = defaultdict(dict)
    with (root / "pages.jsonl").open(encoding="utf-8-sig") as f:
        for p in map(json.loads, f):
            if p["document_id"] in docs:
                pages[p["document_id"]][p["page_number"]] = p["text"]
    return {d: trace(group) for d, group in pages.items()}


def apply(row, n, history, uid, audit):
    old = row["scope_hint"]
    hit = resolve(row, n, history)
    method = "table" if old != "unknown" else "unresolved"
    if hit:
        if old == "unknown":
            row["scope_hint"] = hit[0]
            row["section_hint"] = hit[1]
            row["flags"] = " ".join(
                x for x in row["flags"].split() if x != "unknown_scope"
            )
            method = "same_page" if n == hit[2] else "previous_page"
        elif old != hit[0]:
            method = "conflict"
            row["scope_hint"] = "unknown"
            row["flags"] = (row["flags"] + " unknown_scope scope_conflict").strip()
    audit.append(
        dict(
            register_id=uid,
            previous=old,
            scope=row["scope_hint"],
            method=method,
            header_page=hit[2] if hit else "",
            normalized_line=hit[3] if hit else "",
            heading=hit[1] if hit else row["section_hint"],
        )
    )


def export(out, audit):
    write(
        out / "scope_trace.csv",
        audit,
        "register_id previous scope method header_page normalized_line heading".split(),
    )
