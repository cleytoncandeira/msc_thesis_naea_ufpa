"""Candidate mentions and separate NC register index. Never assign a corrective action by proximity."""

import hashlib
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from .audit_context import code, digest
from .audit_identity import date_check
from .domain import fold
from .storage import read, write

header = re.compile(r"descricao da nc\s+acao corretiva")
level = re.compile(r"\b(maior|menor|mayor|major|minor)\b")


def key(x):
    return tuple(x[k] for k in ("block_id", "criterion_id", "source", "sequence"))


def index(root, blocks):
    names = {r["block_id"].split("#")[0]: r["pdf"] for r in blocks.values()}
    spans = defaultdict(list)
    for r in read(root / "audit_blocks/blocks.csv"):
        spans[r["document_id"]].append(
            (int(r["start_page"]), int(r["last_code_page"]), r["block_id"])
        )
    rows = []
    paths = {}
    pairs = defaultdict(set)
    todo = defaultdict(set)
    with (root / "pages.jsonl").open(encoding="utf-8-sig") as f:
        for l in f:
            p = json.loads(l)
            d = p["document_id"]
            n = p["page_number"]
            paths[d] = p["document_path"]
            t = fold(p["text"])
            h = header.search(t)
            if not h:
                continue
            previous = [v for v in spans[d] if v[1] <= n]
            prior = max(previous)[2] if previous else ""
            ids = sorted(set(code.findall(t[h.end() :])))
            for i in ids:
                pairs[d, i].add(n)
            todo[d].add(n)
            rows.append(
                dict(
                    document_id=d,
                    pdf=names.get(d, re.split(r"[/\\]", paths[d])[-1]),
                    page=n,
                    preceding_block_hint=prior,
                    indicator_strings=" ".join(ids),
                    level_terms=" ".join(sorted(set(level.findall(t[h.end() :])))),
                    header_count=len(header.findall(t)),
                )
            )
    return rows, pairs, paths, todo


def export(root, paths, todo):
    import pymupdf

    temp = root / "nc_registers.zip.tmp"
    stats = Counter()
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as z:
        with z.open("registers.jsonl", "w") as stream:
            for d, nums in sorted(todo.items()):
                path = Path(paths[d])
                if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != d:
                    raise ValueError(path.name)
                with pymupdf.open(path) as doc:
                    for n in sorted(nums):
                        page = doc[n - 1]
                        data = dict(document_id=d, page=n, tables=[])
                        try:
                            finder = page.find_tables()
                            for t in finder.tables:
                                data["tables"].append(
                                    dict(
                                        bbox=t.bbox,
                                        rows=t.extract(),
                                        cells=[r.cells for r in t.rows],
                                    )
                                )
                        except Exception as e:
                            stats["errors"] += 1
                            data["error"] = str(e)
                        if not any(
                            header.search(fold(" ".join(v or "" for v in r)))
                            for t in data["tables"]
                            for r in t["rows"]
                        ):
                            data["words"] = page.get_text("words")
                            stats["word_fallback"] += 1
                        stream.write(
                            (json.dumps(data, ensure_ascii=False) + "\n").encode()
                        )
                        stats["pages"] += 1
        z.writestr("summary.json", json.dumps(stats))
    temp.replace(root / "nc_registers.zip")
    print(dict(stats))


def main(root, geometry=False):
    out = root / "audit_events"
    out.mkdir(exist_ok=True)
    src = root / "audit_context"
    blocks = {r["block_id"]: r for r in read(root / "audit_cells/blocks.csv")}
    evidence = {
        (r["block_id"], r["criterion_id"]): r
        for r in read(root / "audit_cells/evidence.csv")
    }
    registers, pairs, paths, todo = index(root, blocks)
    preceding = {
        (r["document_id"], r["page"]): r["preceding_block_hint"] for r in registers
    }
    refs = defaultdict(list)
    for r in read(src / "references.csv"):
        refs[key(r)].append(r)
    events = []
    links = []
    other = []
    seen = set()
    for m in read(src / "mentions.csv"):
        k = key(m)
        b = blocks[k[0]]
        d = k[0].split("#")[0]
        if k in seen:
            raise ValueError("Duplicate mention")
        seen.add(k)
        text = evidence[k[:2]][k[2]]
        if digest(k[1] + "|" + " ".join(text.split())) != m["text_id"]:
            raise ValueError("Stale context")
        if (
            k[2] != "candidate"
            or m["signal"] not in ("finding_language", "label_only")
            or m["prior_wording"] == "True"
        ):
            other.append(m)
            continue
        uid = digest("|".join(k + (m["text_id"],)))
        group = digest("|".join((m["text_id"], k[3])))
        ids = sorted({r["indicator"] for r in refs[k]})
        common = dict(
            candidate_id=uid,
            block_id=k[0],
            pdf=m["pdf"],
            criterion_id=k[1],
            marker_page=m["marker_page"],
        )
        matched = near = False
        for i in ids:
            levels = sorted(
                {
                    r["explicit_level"]
                    for r in refs[k]
                    if r["indicator"] == i and r["explicit_level"]
                }
            )
            pages = sorted(pairs[d, i])
            nearby = [n for n in pages if preceding[d, n] == k[0]]
            near = near or bool(nearby)
            matched = matched or bool(pages)
            links.append(
                dict(
                    **common,
                    indicator=i,
                    explicit_levels=" ".join(levels),
                    nearest_block_pages=" ".join(map(str, nearby)),
                    same_pdf_register_pages=" ".join(map(str, pages)),
                    link_status="unverified" if pages else "no_match",
                )
            )
        events.append(
            dict(
                **common,
                wording_id=group,
                sequence=k[3],
                signal=m["signal"],
                organization_candidate=b["organization_candidate"],
                organization_source=b["source"],
                certificate=b["certificate"],
                date_raw=b["date_raw"],
                date_check=date_check(b["date_raw"]),
                farm_hints=m["farm_hints"],
                scope_hint=m["scope_hint"],
                group_standard_hint=m["group_standard_hint"],
                reference_check=m["reference_check"],
                indicators=" ".join(ids),
                nearest_block_hint=near,
                register_hint=matched,
                segment=m["segment"],
                flags=m["flags"],
                status="unvalidated",
            )
        )
    if not set(refs) <= seen:
        raise ValueError("Orphan indicator")
    freq = Counter(e["wording_id"] for e in events)
    for e in events:
        e["wording_copies"] = freq[e["wording_id"]]
    for name, data in [
        ("candidates", events),
        ("indicators", links),
        ("other_mentions", other),
        ("register_pages", registers),
    ]:
        if data:
            write(out / (name + ".csv"), data, list(data[0]))
        else:
            (out / (name + ".csv")).write_text("", encoding="utf8")
    report = dict(
        mentions=len(seen),
        candidate_mentions=len(events),
        signals=Counter(e["signal"] for e in events),
        distinct_wording_positions=len(freq),
        other_mentions=len(other),
        with_indicator=sum(bool(e["indicators"]) for e in events),
        with_farm_hint=sum(bool(e["farm_hints"]) for e in events),
        indicator_links=len(links),
        with_labelled_level=sum(bool(r["explicit_levels"]) for r in links),
        nearest_block_hint=sum(e["nearest_block_hint"] for e in events),
        register_documents=len(todo),
        register_pages=len(registers),
        same_pdf_indicator_hint=sum(e["register_hint"] for e in events),
    )
    s = json.dumps(report, indent=2)
    print(s)
    (out / "summary.json").write_text(s, encoding="utf8")
    if geometry:
        export(root, paths, todo)
