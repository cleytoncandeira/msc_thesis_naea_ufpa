"""Locate candidate RTRS assessment sections, not unique audit events."""

import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict

codes = [f"{p}.{j}" for p, n in enumerate([3, 5, 4, 5, 11], 1) for j in range(1, n + 1)]
start = re.compile(
    r"principio criterio desempenho do cliente|principio criterios desempeno del solicitante|(?:principio|principle) 1\s*:\s*(?:cumpri|cumpli|legal|conform)"
)
token = re.compile(r"(?<![\w.,])([1-5]\.\s*\d{1,2})(?!\w|[.,]\d)")


def norm(s):
    return " ".join(
        unicodedata.normalize("NFKD", s.lower())
        .encode("ascii", "ignore")
        .decode()
        .split()
    )


def analyze(pages):
    lines = [
        (n, t.strip())
        for n, s in sorted(pages.items())
        for t in s.splitlines()
        if t.strip()
    ]
    normalized = [norm(t) for n, t in lines]
    anchors = [i for i, t in enumerate(normalized) if start.search(t)]
    for a, b in zip(anchors, anchors[1:] + [len(lines)]):
        context = " ".join(normalized[max(0, a - 4) : a])
        if re.search(r"(?:padrao de milho|milho responsavel)[^;]{0,45}$", context):
            continue
        chain = []
        for k in range(a, b):
            if re.search(
                r"principio criterios desempenho do cliente|anexo i - cadeia de custodia|identificacao de material produzido",
                normalized[k],
            ):
                break
            for m in token.finditer(lines[k][1]):
                c = "".join(m[1].split())
                if c not in codes:
                    continue
                j = codes.index(c)
                if j > len(chain):
                    continue
                if j == len(chain):
                    chain.append(k)
                if len(chain) == 28:
                    break
            if len(chain) == 28:
                break
        yield (
            lines[a][0],
            lines[a][1],
            [(codes[j], lines[k][0], lines[k][1]) for j, k in enumerate(chain)],
        )


def main(root):
    docs = defaultdict(dict)
    names = {}
    with (root / "pages.jsonl").open(encoding="utf-8-sig") as f:
        for line in f:
            p = json.loads(line)
            d, n = p["document_id"], p["page_number"]
            if n in docs[d] or d != "sha256:" + p["document_sha256"]:
                raise ValueError("Duplicate page or inconsistent document ID")
            docs[d][n] = p["text"]
            names[d] = re.split(r"[/\\]", p["document_path"])[-1]
    out = root / "audit_blocks"
    out.mkdir(exist_ok=True)
    blocks, refs, review = [], [], []
    for d, pages in docs.items():
        if sorted(pages) != list(range(1, len(pages) + 1)):
            raise ValueError("Missing page in " + d)
        found = list(analyze(pages))
        if not found:
            review.append([d, names[d], 0, "no_anchor"])
        for i, (page, title, rows) in enumerate(found, 1):
            key = f"{d}#{i}"
            if len(rows) < 28:
                review.append([d, names[d], page, "prefix_" + str(len(rows))])
                continue
            # Compare complete page spans. Keep every occurrence and its provenance.
            span = " ".join(norm(pages[n]) for n in range(page, rows[-1][1] + 1))
            digest = hashlib.sha256(span.encode()).hexdigest()
            blocks.append(
                [d, names[d], key, page, rows[-1][1], title, "candidate", digest]
            )
            refs.extend([[key, *r] for r in rows])
    freq = Counter(r[-1] for r in blocks)
    repeated = sorted((r for r in blocks if freq[r[-1]] > 1), key=lambda r: r[-1])
    header = "document_id pdf block_id start_page last_code_page heading status normalized_span_sha256"
    for file, head, data in [
        ("blocks", header, blocks),
        ("repeated_spans", header, repeated),
        ("markers", "block_id criterion_id page source_line", refs),
        ("review", "document_id pdf page reason", review),
    ]:
        with (out / (file + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(head.split())
            w.writerows(data)
    counts = Counter(r[0] for r in blocks)
    report = dict(
        distinct_normalized_spans=len(freq),
        repeated_groups=sum(n > 1 for n in freq.values()),
        documents=len(docs),
        pages=sum(map(len, docs.values())),
        complete_candidate_blocks=len(blocks),
        documents_by_block_count=dict(sorted(Counter(counts[d] for d in docs).items())),
        review_rows=len(review),
    )
    result = json.dumps(report, indent=2)
    (out / "summary.json").write_text(result, encoding="utf8")
    print(result)
