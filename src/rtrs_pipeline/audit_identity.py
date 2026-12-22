"""Link candidate sections to raw audit labels. No automatic merges."""

import csv
import json
import re
from collections import Counter, defaultdict
from datetime import datetime

from .audit_blocks import norm

labels = {
    "organization": r"(?:nome da organizacao(?! certificada)|nombre de la organizacion|nome do cliente|nome da fazenda\s*/)",
    "date": r"(?:(?:\d+\.\d+\.? )?datas? (?:d[ae] )?auditoria(?: de vigilancia)?|fechas? de auditoria|audit date)",
    "certificate": r"(?:codigo do certificado|codigo del certificado|n[0o]? certificado|numero do certificado)",
}


def extract(text):
    for raw in text.splitlines():
        line = " ".join(raw.split())
        for field, rx in labels.items():
            m = re.match(rx + r"(?=[: ]|$)[: ]*", norm(line))
            if not m:
                continue
            value = line[m.end() :].strip(" :-–")
            if not value:
                continue
            if field == "date" and not re.search(r"\b20\d\d\b", value):
                continue
            if field == "certificate" and not re.search(r"\d", value):
                continue
            yield field, value, line


def date_check(raw):
    if not raw:
        return "missing"
    dates = re.findall(r"(?<![0-9/])\d{1,2}/\d{1,2}/20\d{2}\b", raw)
    try:
        parsed = [datetime.strptime(v, "%d/%m/%Y") for v in dates]
    except ValueError:
        return "invalid_calendar_date"
    if parsed != sorted(parsed):
        return "descending"
    return "ordered_full_dates" if len(parsed) > 1 else "insufficient_full_dates"


def write(out, name, rows, keys):
    with (out / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def main(root):
    with (root / "audit_blocks" / "blocks.csv").open(
        encoding="utf-8-sig", newline=""
    ) as f:
        blocks = list(csv.DictReader(f))
    pages = defaultdict(dict)
    with (root / "pages.jsonl").open(encoding="utf-8-sig") as f:
        for line in f:
            p = json.loads(line)
            pages[p["document_id"]][p["page_number"]] = list(extract(p["text"]))
    out = root / "audit_identity"
    out.mkdir(exist_ok=True)
    prev = Counter()
    rows = []
    sources = []
    spans = defaultdict(list)
    keys = defaultdict(list)
    for block in blocks:
        d = block["document_id"]
        end = int(block["start_page"])
        if end not in pages[d] or end < prev[d]:
            raise ValueError("Check input and block order")
        row = {
            k: block[k]
            for k in [
                "block_id",
                "pdf",
                "start_page",
                "last_code_page",
                "normalized_span_sha256",
            ]
        }
        found = defaultdict(dict)
        for n in range(prev[d] + 1, end + 1):
            for field, value, line in pages[d][n]:
                found[field][norm(value)] = value
                sources.append(
                    dict(
                        block_id=row["block_id"],
                        page=n,
                        field=field,
                        value=value,
                        source_line=line,
                    )
                )
        prev[d] = int(block["last_code_page"])
        for field in labels:
            vals = found[field]
            row[field] = next(iter(vals.values())) if len(vals) == 1 else ""
            row[field + "_status"] = ["missing", "candidate", "multiple"][
                min(2, len(vals))
            ]
        row["date_check"] = date_check(row["date"])
        spans[row["normalized_span_sha256"]].append(row)
        if row["date"] and row["organization"]:
            keys[norm(row["organization"]), norm(row["date"])].append(row)
        rows.append(row)
    for group in spans.values():
        status = "single_span"
        if len(group) > 1:
            values = {k: {norm(r[k]) for r in group if r[k]} for k in labels}
            status = "insufficient"
            if any(len(v) > 1 for v in values.values()):
                status = "conflict"
            elif all(r["organization"] and r["date"] for r in group):
                status = "matching_labels"
        for r in group:
            r["span_check"] = status
    for r in rows:
        group = keys.get((norm(r["organization"]), norm(r["date"])), [])
        r["same_labels_different_spans"] = (
            len({x["normalized_span_sha256"] for x in group}) > 1
        )
    if not rows:
        raise ValueError("No blocks")
    write(out, "identity", rows, list(rows[0]))
    write(
        out, "sources", sources, ["block_id", "page", "field", "value", "source_line"]
    )
    write(
        out,
        "repeats",
        [
            r
            for r in rows
            if r["span_check"] != "single_span" or r["same_labels_different_spans"]
        ],
        list(rows[0]),
    )
    write(
        out,
        "date_alerts",
        [r for r in rows if r["date_check"] in ("descending", "invalid_calendar_date")],
        list(rows[0]),
    )
    summary = dict(
        date_checks=Counter(r["date_check"] for r in rows),
        blocks=len(rows),
        fields={k: Counter(r[k + "_status"] for r in rows) for k in labels},
        organization_and_date=sum(map(len, keys.values())),
        repeated_span_groups=Counter(
            g[0]["span_check"] for g in spans.values() if len(g) > 1
        ),
        same_labels_different_span_groups=sum(
            len({r["normalized_span_sha256"] for r in g}) > 1 for g in keys.values()
        ),
    )
    result = json.dumps(summary, indent=2)
    (out / "summary.json").write_text(result, encoding="utf8")
    print(result)
