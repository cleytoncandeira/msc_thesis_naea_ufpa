"""Recover bounded answers from coordinates without changing original evidence."""

import re

from .domain import norm


def spatial(ctx, page):
    code = ctx["criterion_id"]
    if ctx["layout"] == "overlapping_context":
        hits = []
        for t in page["tables"]:
            for row, boxes in zip(t["rows"], t["cells"]):
                for s, box in zip(row, boxes):
                    if not box or not s:
                        continue
                    match = re.fullmatch(
                        re.escape(code) + r"\.?\s*\n\s*(Auditoria\b.+)",
                        s.strip(),
                        re.S | re.I,
                    )
                    if (
                        match
                        and len(match[1]) > 60
                        and not re.search(r"(?m)^\s*[1-5]\.\d+\s*$", match[1])
                    ):
                        hits.append(("celula_composta", match[1], box))
        return hits[0] if len(hits) == 1 else ("", "", [])
    if ctx["layout"] != "mixed_columns" or page["tables"]:
        return "", "", []
    words = page.get("words", [])
    lines = ctx["raw_context"].splitlines()
    anchors = [w for w in words if w[4].rstrip(".") == code]
    if len(anchors) != 1 or not lines or not lines[0].startswith(code + ". "):
        return "", "", []
    x, y = anchors[0][:2]
    rows = []
    for w in sorted(words, key=lambda w: w[1]):
        if w[1] < y - 1:
            continue
        if not rows or w[1] - rows[-1][0][1] > 1.5:
            rows.append([])
        rows[-1].append(w)
    body = []
    for i, row in enumerate(rows):
        row.sort(key=lambda w: w[0])
        text = " ".join(w[4] for w in row)
        if i and re.match(
            r"^(?:[1-5]\.\d+\.?\s|principio\b|requisito|anexo|pag(?:ina)?\b)",
            norm(text),
        ):
            break
        if i >= len(lines):
            break
        if norm(text) != norm(lines[i]) or abs(row[0][0] - x) > 4:
            return "", "", []
        if i and not (
            i == 1 and norm(text) == "praticas" and norm(lines[0]).endswith("boas")
        ):
            body.extend(row)
    value = " ".join(w[4] for w in body)
    if len(value) < 35 or not value[0].isupper():
        return "", "", []
    return (
        "coordenadas",
        value,
        [
            min(w[0] for w in body),
            min(w[1] for w in body),
            max(w[2] for w in body),
            max(w[3] for w in body),
        ],
    )
