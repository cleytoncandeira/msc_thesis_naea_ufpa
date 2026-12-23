"""Read NC table rows and propose links, keeping scope and uncertainty explicit."""

import json
import re
import zipfile
from collections import Counter, defaultdict

from . import scope as scope_trace
from .audit_context import code, digest
from .audit_events import level
from .domain import fold
from .storage import read, write


def parse(p):
    section = farm = ""
    for ti, t in enumerate(p["tables"], 1):
        for j, r in enumerate(t["rows"]):
            cols = [i for i, v in enumerate(r) if v and v.strip()]
            if not cols:
                continue
            vals = [" ".join(r[i].split()) for i in cols]
            text = " ".join(vals)
            if re.match(r"^(?:[\d.]+ )?registro de nao[- ]conformidades", fold(text)):
                section = text
                farm = ""
                continue
            if (
                len(vals) <= 2
                and re.match(r"^(?:fazenda|finca)\b", fold(text))
                and len(text) < 110
            ):
                farm = text
                continue
            if len(vals) < 3 or not code.match(vals[0]):
                continue
            if len(vals) > 3 and not level.fullmatch(fold(vals[1])):
                continue
            if len(vals) > 4:
                continue
            boxes = t["cells"][j]
            key, desc, act = cols[0], cols[-2], cols[-1]
            if not all(boxes[i] for i in (key, desc, act)):
                continue
            bounds = min(boxes[key][3], boxes[act][3])
            parts = {desc: [vals[-2]], act: [vals[-1]]}
            tail = j
            for q in range(j + 1, len(t["rows"])):
                cells = t["cells"][q]
                row = t["rows"][q]
                if any(v and v.strip() for v in row[:desc]):
                    break
                for i in parts:
                    box = cells[i]
                    if (
                        box
                        and box[1] < bounds - 0.5
                        and box[3] <= bounds + 1
                        and row[i]
                        and row[i].strip()
                    ):
                        parts[i].append(" ".join(row[i].split()))
                        tail = q
                if all(not b or b[1] >= bounds - 0.5 for b in cells):
                    break
            description = " ".join(parts[desc])
            action = " ".join(parts[act])
            raw = " ".join(vals[:-2])
            severity = sorted(set(level.findall(fold(raw))))
            ids = sorted(set(code.findall(vals[0])))
            flags = []
            if re.search(r"\b[a-z]{5,}\b", level.sub("", fold(vals[0]))):
                ids = [code.match(vals[0])[0]]
                flags.append("prose_in_indicator")
            if len(severity) != 1:
                flags.append("check_level")
            if len(ids) > 1:
                flags.append("multiple_indicators")
            if tail == len(t["rows"]) - 1:
                flags.append("table_edge")
            if len(action) < 10 or fold(action) in ("nao aplicavel", "nao se aplica"):
                flags.append("check_action")
            if len(description) < 15 or description == action:
                flags.append("check_description")
            s = fold(section)
            scope = (
                "custody"
                if "custodia" in s
                else "group"
                if "grupal" in s
                else "production"
                if "producao" in s
                else "unknown"
            )
            if scope == "unknown":
                flags.append("unknown_scope")
            yield dict(
                table=ti,
                row=j + 1,
                last_row=tail + 1,
                indicator_raw=raw,
                indicators=" ".join(ids),
                level_terms=" ".join(severity),
                description=description,
                action_or_evidence=action,
                section_hint=section,
                scope_hint=scope,
                farm_heading_hint=farm,
                flags=" ".join(flags),
                source_boxes=json.dumps([boxes[i] for i in cols]),
                wording_id=digest(
                    json.dumps([raw, description, action], ensure_ascii=False)
                ),
            )


def main(root):
    src = root / "audit_events"
    out = root / "audit_registers"
    out.mkdir(exist_ok=True)
    index = {
        (x["document_id"], int(x["page"])): x for x in read(src / "register_pages.csv")
    }
    histories = scope_trace.load(root, {d for d, n in index})
    audit = []
    records = []
    links = []
    seen = set()
    lookup = defaultdict(list)
    review = []
    with zipfile.ZipFile(root / "nc_registers.zip") as z:
        for p in map(json.loads, z.open("registers.jsonl")):
            d, n = p["document_id"], p["page"]
            if (d, n) in seen:
                raise ValueError("Duplicate register page")
            seen.add((d, n))
            meta = index[d, n]
            block = meta["preceding_block_hint"]
            parsed = list(parse(p))
            if not parsed or p.get("error"):
                review.append(
                    dict(
                        pdf=meta["pdf"],
                        page=n,
                        reason=p.get("error") or "no_supported_row",
                    )
                )
            for row in parsed:
                uid = f"{d}:{n}:{row['table']}:{row['row']}"
                scope_trace.apply(row, n, histories.get(d, {}), uid, audit)
                obj = dict(
                    register_id=uid,
                    pdf=meta["pdf"],
                    page=n,
                    preceding_block_hint=block,
                    **row,
                )
                records.append(obj)
                if block:
                    for i in row["indicators"].split():
                        lookup[block, i].append(obj)
    scope_trace.export(out, audit)
    if seen != set(index):
        raise ValueError("Register inventory mismatch")
    candidates = {x["candidate_id"]: x for x in read(src / "candidates.csv")}
    for ref in read(src / "indicators.csv"):
        cid = ref["candidate_id"]
        c = candidates[cid]
        i = ref["indicator"]
        group = c["group_standard_hint"] == "True"
        for r in lookup[c["block_id"], i]:
            scope = r["scope_hint"]
            conflict = (
                scope == "custody"
                or (scope == "group" and not group)
                or (scope == "production" and group)
            )
            a = set(ref["explicit_levels"].split())
            b = set(r["level_terms"].split())
            issue = (
                "scope_mismatch"
                if conflict
                else "level_conflict"
                if a and b and not a & b
                else "unknown_scope"
                if scope == "unknown"
                else "compatible_hint"
            )
            links.append(
                dict(
                    candidate_id=cid,
                    indicator=i,
                    register_id=r["register_id"],
                    pdf=r["pdf"],
                    page=r["page"],
                    check=issue,
                    status="unverified",
                )
            )
    counts = Counter((x["candidate_id"], x["indicator"]) for x in links)
    byid = {r["register_id"]: r for r in records}
    checks = []
    for x in links:
        ident = (x["candidate_id"], x["indicator"])
        x["options"] = counts[ident]
        r = byid[x["register_id"]]
        if x["check"] == "level_conflict" or (
            counts[ident] == 1 and x["check"] == "compatible_hint"
        ):
            checks.append(
                dict(
                    **x,
                    segment=candidates[x["candidate_id"]]["segment"],
                    indicator_raw=r["indicator_raw"],
                    description=r["description"],
                    action_or_evidence=r["action_or_evidence"],
                    review_decision="",
                )
            )
    for name, rows in [
        ("comparison_template", checks),
        ("register_rows", records),
        ("link_candidates", links),
        ("page_review", review),
    ]:
        if rows:
            write(out / (name + ".csv"), rows, list(rows[0]))
        else:
            (out / (name + ".csv")).write_text("", encoding="utf8")
    report = dict(
        single_compatible_links=sum(x["check"] == "compatible_hint" for x in checks),
        pages=len(seen),
        rows=len(records),
        documents=len({r["pdf"] for r in records}),
        pages_without_rows=len(review),
        reconstructed=sum(r["last_row"] > r["row"] for r in records),
        levels=Counter(r["level_terms"] or "unspecified" for r in records),
        scopes=Counter(r["scope_hint"] for r in records),
        distinct_wordings=len({r["wording_id"] for r in records}),
        candidates_with_links=len({x["candidate_id"] for x in links}),
        pair_checks=Counter(x["check"] for x in links),
        compatible_candidates=len(
            {x["candidate_id"] for x in links if x["check"] == "compatible_hint"}
        ),
    )
    result = json.dumps(report, indent=2)
    (out / "summary.json").write_text(result, encoding="utf8")
    print(result)
