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
    if (
        len(anchors) != 1
        or not lines
        or not re.match(re.escape(code) + r"\.?\s", lines[0])
    ):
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
            r"^(?:[1-5]\.\d+\.?\s|ce_mod_|imaflora - instituto|principio\b|requisito|anexo|pag(?:ina)?\b)",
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


def adjacent(ctx, page):
    """Locate a unique answer whose vertical extent contains the label midpoint."""
    c = re.escape(ctx["criterion_id"])
    matches = []
    for t in page["tables"]:
        cells = [
            (norm(v), v, b)
            for row, boxes in zip(t["rows"], t["cells"])
            for v, b in zip(row, boxes)
            if v and b
        ]
        for label, _, box in cells:
            if not re.match(
                r"^(?:criterio |4 )?" + c + r"(?:\s|:|$)", label
            ) and not re.fullmatch("[a-z]" + c, label):
                continue
            mid = (box[1] + box[3]) / 2
            for s, v, b in cells:
                if (
                    b[0] < box[2] - 1
                    or not b[1] < mid < b[3]
                    or len(s) < 32
                    or not re.search("[a-z]", s)
                ):
                    continue
                if re.search(r"\bcriterio [1-5]\.\d+\b", s):
                    continue
                matches.append((v, b))
    if matches:
        longest = max(matches, key=lambda h: len(norm(h[0])))[0]
        if all(norm(v) in norm(longest) for v, b in matches):
            matches = [p for p in matches if p[0] == longest]
    if len({norm(v) for v, b in matches}) == 1:
        v, b = matches[0]
        return "celula_alinhada", v, b
    return "", "", []
