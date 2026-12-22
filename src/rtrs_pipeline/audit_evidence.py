"""Build traceable candidate passages from existing OCR/native text. Never infer compliance."""

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .audit_blocks import codes, norm

stop = re.compile(
    r"^(?:criterio\s*5\.12\b|5\.12\b|principio [1-5]:|principle [1-5]:|anexo\b|annex\b|(?:\d+\.)+\s*(?:requisitos|requerimientos|resultados|cadeia de custodia)|1\.1\s+identifica|criterio 1\.1\b|informacao correspondente ao criterio: 1\.1\b|\d+\.\s*(?:nao conformidades|conclusao))"
)
nc = re.compile(
    r"\b(?:nao[ -]conformidades?|no conformidad(?:es)?|non[ -]conformit(?:y|ies)|n/?cs?)\b"
)


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write(path, rows, keys):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def name_candidates(lines):
    names = {}
    for i, (page, no, t) in enumerate(lines):
        if norm(t) != "nome da fazenda /":
            continue
        for j in (i + 1, i + 2):
            if j + 1 >= len(lines):
                continue
            n, k, v = lines[j]
            if (
                n == page
                and norm(lines[j + 1][2]) == "grupo"
                and norm(v) not in ("grupo", "nome do titular /")
            ):
                names[norm(v)] = (v, n, k)
    return list(names.values())


def main(root):
    csv.field_size_limit(10000000)
    blocks = read(root / "audit_blocks/blocks.csv")
    identity = {r["block_id"]: r for r in read(root / "audit_identity/identity.csv")}
    markers = defaultdict(list)
    for r in read(root / "audit_blocks/markers.csv"):
        markers[r["block_id"]].append(r)
    docs = defaultdict(list)
    with (root / "pages.jsonl").open(encoding="utf-8-sig") as f:
        for line in f:
            p = json.loads(line)
            docs[p["document_id"]].extend(
                (p["page_number"], i, t.strip())
                for i, t in enumerate(p["text"].splitlines(), 1)
                if t.strip()
            )
    names = {d: name_candidates(lines) for d, lines in docs.items()}
    out = root / "audit_evidence"
    out.mkdir(exist_ok=True)
    passages = []
    links = []
    alerts = []
    for b in blocks:
        key = b["block_id"]
        row = identity[key]
        d = b["document_id"]
        lines = docs[d]
        org = row["organization"]
        source = "block_label" if org else "unresolved"
        page = no = ""
        if not org and row["organization_status"] == "missing" and len(names[d]) == 1:
            v, n, k = names[d][0]
            if n <= int(b["start_page"]):
                org, page, no, source = v, n, k, "document_hint"
        links.append(
            dict(
                block_id=key,
                pdf=b["pdf"],
                organization_candidate=org,
                source=source,
                hint_page=page,
                hint_line=no,
                date_raw=row["date"],
                certificate=row["certificate"],
            )
        )
        if [r["criterion_id"] for r in markers[key]] != codes:
            raise ValueError(key)
        a = next(
            i
            for i, (n, k, t) in enumerate(lines)
            if n == int(b["start_page"]) and t == b["heading"]
        )
        positions = []
        for m in markers[key]:
            a = next(
                i
                for i in range(a, len(lines))
                if lines[i][0] == int(m["page"]) and lines[i][2] == m["source_line"]
            )
            positions.append(a)
        centered = norm(b["heading"]).startswith("principio criter")
        for j, i in enumerate(positions):
            n, k, t = lines[i]
            end = (
                positions[j + 1]
                if j < 27
                else next(
                    (u for u in range(i + 1, len(lines)) if lines[u][0] > n), len(lines)
                )
            )
            left = i
            mode = "mixed_columns"
            if centered:
                mode = "overlapping_context"
                left = max(
                    positions[j - 1] + 1
                    if j
                    else next(
                        z for z in range(i, -1, -1) if lines[z][2] == b["heading"]
                    )
                    + 1,
                    i - 6,
                )
                left = min(i, left)
                end = min(end, i + 7)
            elif norm(t).startswith("criterio "):
                mode = "heading"
            boundary = "next_marker" if j < 27 else "page_limit"
            if centered:
                boundary = "window"
            for u in range(i + 1, end):
                if stop.search(norm(lines[u][2])):
                    end = u
                    boundary = "section"
                    break
            chunk = lines[left : max(i + 1, end)]
            s = "\n".join(x[2] for x in chunk)
            candidate = ""
            if mode == "heading" and boundary != "page_limit":
                body = [x[2] for x in chunk[1:]]
                for offset, v in enumerate(body[:4]):
                    if re.match(
                        r"^(evidenciad|verificou-se|constatou-se|foi verificad|se verific|se constat|conforme (?:avalia|entrevista|analise|verifica)|fortalezas|para ambas as fazendas foram evidenciad)",
                        norm(v),
                    ):
                        candidate = " ".join(body[offset:])
                        break
            passages.append(
                dict(
                    block_id=key,
                    criterion_id=codes[j],
                    marker_page=n,
                    marker_line=k,
                    start_page=chunk[0][0],
                    start_line=chunk[0][1],
                    end_page=chunk[-1][0],
                    end_line=chunk[-1][1],
                    layout=mode,
                    boundary=boundary,
                    raw_context=s,
                    evidence_candidate=candidate,
                    status="unvalidated",
                )
            )
            for pn, ln, txt in chunk:
                if nc.search(norm(txt)):
                    alerts.append(
                        dict(
                            block_id=key,
                            criterion_context=codes[j],
                            page=pn,
                            line=ln,
                            mention=txt,
                        )
                    )
    summary = dict(
        blocks=len(links),
        positions=len(passages),
        organization_sources=Counter(x["source"] for x in links),
        layouts=Counter(x["layout"] for x in passages),
        candidate_bodies=sum(bool(x["evidence_candidate"]) for x in passages),
        nc_mention_source_lines=len(
            {(x["block_id"], x["page"], x["line"]) for x in alerts}
        ),
    )
    write(out / "blocks.csv", links, list(links[0]))
    write(out / "contexts.csv", passages, list(passages[0]))
    write(
        out / "mentions.csv",
        alerts,
        "block_id criterion_context page line mention".split(),
    )
    result = json.dumps(summary, indent=2)
    (out / "summary.json").write_text(result, encoding="utf8")
    print(result)


def collect_tables(root):
    """Collect table geometry only for ambiguous pages. No network or OCR."""
    import hashlib
    import zipfile

    import pymupdf

    out = root / "audit_evidence"
    selected = defaultdict(set)
    for r in read(out / "contexts.csv"):
        if r["evidence_candidate"]:
            continue
        d = r["block_id"].split("#")[0]
        selected[d].update(range(int(r["start_page"]), int(r["end_page"]) + 1))
    paths = {
        r["document_id"]: Path(r["document_path"]) for r in read(root / "documents.csv")
    }
    target = root / "rtrs_tables.zip"
    temp = target.with_suffix(".tmp")
    stats = Counter()
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as z:
        with z.open("tables.jsonl", "w") as f:
            for d, nums in selected.items():
                path = paths[d]
                if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != d:
                    raise ValueError("PDF changed: " + path.name)
                with pymupdf.open(path) as doc:
                    for n in sorted(nums):
                        page = doc[n - 1]
                        record = dict(document_id=d, page=n, tables=[])
                        try:
                            finder = page.find_tables()
                            for table in finder.tables:
                                record["tables"].append(
                                    dict(
                                        bbox=table.bbox,
                                        rows=table.extract(),
                                        cells=[row.cells for row in table.rows],
                                    )
                                )
                        except Exception as e:
                            record["error"] = str(e)
                            stats["errors"] += 1
                        if not record["tables"]:
                            record["words"] = page.get_text("words")
                            stats["fallback"] += 1
                        stats["pages"] += 1
                        f.write(
                            (json.dumps(record, ensure_ascii=False) + "\n").encode()
                        )
        z.writestr("summary.json", json.dumps(stats))
    temp.replace(target)
    print(target, dict(stats))
