"""Reconcile marker pages with cell geometry. Retain fragments, never infer compliance."""

import json
import re
import zipfile
from collections import Counter

from .domain import codes, norm
from .storage import read, write


def cells(page):
    for ti, t in enumerate(page["tables"]):
        for ri, r in enumerate(t["rows"]):
            cols = [j for j, s in enumerate(r) if s and s.strip()]
            if not cols:
                continue
            j = cols[-1]
            box = t["cells"][ri][j]
            if not box:
                continue
            yield dict(
                page=page["page"],
                table=ti + 1,
                row=ri + 1,
                column=j + 1,
                bbox=box,
                value=r[j].strip(),
                left=[r[k].strip() for k in cols[:-1]],
                last=ri == len(t["rows"]) - 1,
            )


def find(rows, code, layout):
    for row in rows:
        if not row["left"]:
            continue
        s = row["left"][-1]
        if layout == "overlapping_context":
            if s.rstrip(".") != code:
                continue
        elif not re.match(re.escape(code) + r"\.?(?:\s|$)", s):
            continue
        yield row


def continuation(row, pages, d):
    if not row["last"]:
        return None
    following = pages.get((d, row["page"] + 1), [])
    if not following:
        return None
    r = following[0]
    if r["left"] or r["row"] != 1 or r["column"] == 1:
        return None
    if any(abs(row["bbox"][i] - r["bbox"][i]) > 4 for i in [0, 2]):
        return None
    if not re.search("[a-zA-ZÀ-ÿ]", r["value"]):
        return None
    if re.match(r"(?:\d+\.|principio|criterio|anexo|requisitos)", norm(r["value"])):
        return None
    return r


def main(root):
    src = root / "audit_evidence"
    contexts = read(src / "contexts.csv")
    blocks = {r["block_id"]: r for r in read(src / "blocks.csv")}
    pages = {}
    with zipfile.ZipFile(root / "rtrs_tables.zip") as z:
        for p in map(json.loads, z.open("tables.jsonl")):
            key = p["document_id"], p["page"]
            if key in pages:
                raise ValueError("Duplicate page")
            pages[key] = list(cells(p))
        if len(pages) != json.loads(z.read("summary.json"))["pages"]:
            raise ValueError("Incomplete archive")
    output = []
    sources = []
    seen = set()
    for x in contexts:
        k = x["block_id"]
        d = k.split("#")[0]
        n = int(x["marker_page"])
        c = x["criterion_id"]
        if (k, c) in seen:
            raise ValueError("Duplicate position")
        seen.add((k, c))
        base = dict(
            block_id=k,
            pdf=blocks[k]["pdf"],
            criterion_id=c,
            marker_page=n,
            marker_line=x["marker_line"],
        )
        hits = list(find(pages.get((d, n), []), c, x["layout"]))
        value = x["evidence_candidate"]
        method = "text" if value else "missing"
        extra = ""
        flags = []
        if not value:
            if (d, n) not in pages:
                raise ValueError("Missing marker page")
            if len(hits) > 1:
                method = "ambiguous"
            elif hits:
                h = hits[0]
                if not re.search("[a-zA-ZÀ-ÿ]", h["value"]):
                    method = "placeholder"
                else:
                    value = h["value"]
                    method = "cell"
                    if h["last"]:
                        flags.append("page_edge")
                        more = continuation(h, pages, d)
                        if more:
                            extra = more["value"]
                            sources.append(
                                dict(**base, role="possible_continuation", **more)
                            )
            for h in hits:
                sources.append(dict(**base, role="match", **h))
        if norm(value).startswith("informacao correspondente ao criterio"):
            flags.append("formula")
        if value and len(value) < 40:
            flags.append("short")
        if value and not value.endswith((".", "!", "?", ";", ":")):
            flags.append("open_end")
        if not value:
            flags.append("unresolved")
        output.append(
            dict(
                **base,
                method=method,
                candidate=value,
                possible_continuation=extra,
                flags=" ".join(flags),
                status="unvalidated",
            )
        )
    if seen != {(k, c) for k in blocks for c in codes}:
        raise ValueError("Inconsistent block inventory")
    out = root / "audit_cells"
    out.mkdir(exist_ok=True)
    write(out / "evidence.csv", output, list(output[0]))
    write(
        out / "sources.csv",
        sources,
        [
            "block_id",
            "pdf",
            "criterion_id",
            "marker_page",
            "marker_line",
            "role",
            "page",
            "table",
            "row",
            "column",
            "bbox",
            "value",
            "left",
            "last",
        ],
    )
    write(out / "review.csv", [o for o in output if o["flags"]], list(output[0]))
    counts = Counter(r["block_id"] for r in output if r["candidate"])
    inventory = [
        dict(**b, candidate_count=counts[k], missing_count=len(codes) - counts[k])
        for k, b in blocks.items()
    ]
    write(out / "blocks.csv", inventory, list(inventory[0]))
    report = dict(
        blocks_with_candidates=len(counts),
        blocks_with_all_codes=sum(v == len(codes) for v in counts.values()),
        documents_with_candidates=len({r["pdf"] for r in output if r["candidate"]}),
        pages=len(pages),
        blocks=len(blocks),
        positions=len(output),
        methods=Counter(o["method"] for o in output),
        candidates=sum(bool(o["candidate"]) for o in output),
        possible_continuations=sum(bool(o["possible_continuation"]) for o in output),
        flags=Counter(f for o in output for f in o["flags"].split()),
        review=sum(bool(o["flags"]) for o in output),
    )
    text = json.dumps(report, indent=2)
    (out / "summary.json").write_text(text, encoding="utf8")
    print(text)
