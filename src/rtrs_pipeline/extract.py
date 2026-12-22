"""Non-destructive RTRS extraction v2. Run from repository root using its venv."""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from rtrs_pipeline.extraction_v2 import (
    REQUIRED,
    VERSION,
    consensus,
    document_job,
    dump_atomic,
    fitz,
    get_ocr_info,
    now,
    sha,
)


def natural(path):
    return [
        int(x) if x.isdigit() else x.casefold() for x in re.split(r"(\d+)", str(path))
    ]


def write_csv(path, rows, fields):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:

            def safe(v):
                if isinstance(v, (list, dict)):
                    return json.dumps(v, ensure_ascii=False)
                if (
                    isinstance(v, str)
                    and v.startswith(("=", "+", "@", "-"))
                    and not re.fullmatch(r"-?\d+(?:\.\d+)?", v)
                ):
                    return "'" + v
                return v

            w.writerow({k: safe(r.get(k)) for k in fields})
    os.replace(temp, path)


def sample_even(seq, n):
    if not n or n >= len(seq):
        return seq
    if n == 1:
        return [seq[0]]
    return [seq[round(i * (len(seq) - 1) / (n - 1))] for i in range(n)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--pdf-dir", type=Path, default=ROOT / "data/external_data/audit_reports"
    )
    ap.add_argument("--out-dir", type=Path, default=ROOT / "outputs/extraction_v2")
    ap.add_argument(
        "--limit", type=int, default=0, help="Evenly spaced unique documents, 0=all"
    )
    ap.add_argument(
        "--metadata-pages",
        type=int,
        default=6,
        help="Front pages scanned for metadata labels; 0=all, later scope unresolved",
    )
    ap.add_argument(
        "--max-pages", type=int, default=0, help="Physical pages per document, 0=all"
    )
    ap.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Processes (2 recommended only with sufficient RAM)",
    )
    ap.add_argument("--ocr", choices=["auto", "off"], default="auto")
    ap.add_argument("--languages", default="por+eng+spa")
    ap.add_argument("--dpi", type=int, default=240)
    ap.add_argument("--ocr-timeout", type=int, default=120)
    ap.add_argument("--no-tables", action="store_true")
    ap.add_argument("--review-sample-rate", type=float, default=0.05)
    ap.add_argument(
        "--force", action="store_true", help="Ignore cached outputs for this run"
    )
    args = ap.parse_args(argv)
    if (
        args.limit < 0
        or args.max_pages < 0
        or args.metadata_pages < 0
        or args.workers < 1
        or not 100 <= args.dpi <= 400
        or not 0 <= args.review_sample_rate <= 1
        or args.ocr_timeout < 1
    ):
        ap.error("Invalid parameter range")
    pdf_dir = args.pdf_dir.resolve()
    out = args.out_dir.resolve()
    files = sorted(
        [p for p in pdf_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"],
        key=natural,
    )
    if not files:
        ap.error(f"No PDF in {pdf_dir}")
    out.mkdir(parents=True, exist_ok=True)
    ocr = (
        get_ocr_info(args.languages)
        if args.ocr == "auto"
        else {"exe": None, "languages": [], "missing": [], "version": None}
    )
    config = {
        "version": VERSION,
        "pymupdf": fitz.VersionBind,
        "ocr": args.ocr,
        "ocr_info": ocr,
        "dpi": args.dpi,
        "ocr_timeout": args.ocr_timeout,
        "tables": not args.no_tables,
        "max_pages": args.max_pages,
        "metadata_pages": args.metadata_pages,
    }
    config["signature"] = hashlib.sha256(
        json.dumps(config, sort_keys=True).encode()
    ).hexdigest()[:20]
    # Hash all physical PDFs so counts and duplicates remain traceable even in pilot.
    bysha = {}
    manifest = []
    errors = []
    for f in files:
        try:
            digest = sha(f)
            dup = bysha.get(digest)
            bysha.setdefault(digest, f)
            manifest.append(
                {
                    "document_id": "sha256:" + digest,
                    "path": str(f),
                    "file_name": f.name,
                    "sha256": digest,
                    "size_bytes": f.stat().st_size,
                    "duplicate_of": str(dup or ""),
                    "status": "duplicate" if dup else "unique",
                }
            )
        except OSError as e:
            errors.append({"path": str(f), "error": str(e)})
            manifest.append(
                {"path": str(f), "file_name": f.name, "status": "unreadable"}
            )
    selected = sample_even(list(bysha.items()), args.limit)
    chosen = {d for d, p in selected}
    for r in manifest:
        r["selected_for_extraction"] = r.get("sha256") in chosen
    write_csv(
        out / "document_manifest.csv",
        manifest,
        [
            "document_id",
            "path",
            "file_name",
            "sha256",
            "size_bytes",
            "duplicate_of",
            "status",
            "selected_for_extraction",
        ],
    )
    print(
        f"PDFs={len(files)} unique={len(bysha)} selected={len(selected)} OCR={'+'.join(ocr['languages']) or 'unavailable/off'} missing_languages={','.join(ocr['missing']) or '-'}",
        flush=True,
    )
    tasks = []
    for digest, path in selected:
        cache = out / "cache" / config["signature"] / (digest + ".json")
        if args.force and cache.exists():
            cache.unlink()
        tasks.append((path, digest, str(cache), config))
    cached = 0
    results = []
    if args.workers == 1:
        for i, t in enumerate(tasks, 1):
            r = document_job(t)
            results.append(r)
            cached += int(r["cached"])
            print(
                f"[{i}/{len(tasks)}] {t[0].name} {'cache' if r['cached'] else 'done'}",
                flush=True,
            )
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as pool:
            for i, r in enumerate(pool.map(document_job, tasks), 1):
                results.append(r)
                cached += int(r["cached"])
                print(
                    f"[{i}/{len(tasks)}] {tasks[i - 1][0].name} {'cache' if r['cached'] else 'done'}",
                    flush=True,
                )
    # Each JSONL is streamed and atomically replaced. No legacy paths are modified.
    names = [
        "pages",
        "pages_compatible",
        "words",
        "lines",
        "table_cells",
        "metadata_candidates",
        "criterion_evidence",
    ]
    paths = {n: out / (n + ".jsonl.tmp") for n in names}
    handles = {n: p.open("w", encoding="utf-8") for n, p in paths.items()}

    def emit(n, obj):
        handles[n].write(json.dumps(obj, ensure_ascii=False) + "\n")

    doc_rows = []
    page_rows = []
    field_rows = []
    review = []
    criteria_rows = []
    counts = Counter()
    statuscounts = Counter()
    methods = Counter()
    flags = Counter()

    def review_row(
        doc, kind, key, reason, page=None, box=None, evidence="", candidates=None
    ):
        fingerprint = hashlib.sha256(
            json.dumps(
                [page, box, evidence, candidates or []],
                ensure_ascii=False,
                sort_keys=True,
            ).encode()
        ).hexdigest()
        ident = hashlib.sha256(
            f"{doc['document_id']}|{kind}|{key}|{reason}|{fingerprint}".encode()
        ).hexdigest()[:24]
        review.append(
            dict(
                review_id=ident,
                document_id=doc["document_id"],
                document_path=doc["document_path"],
                review_kind=kind,
                field_or_page=key,
                reason=reason,
                page_number=page,
                bbox_pt=box,
                evidence_text=evidence,
                candidates=candidates or [],
            )
        )

    try:
        for result, (_, current_path) in zip(results, selected):
            doc = json.loads(Path(result["path"]).read_text(encoding="utf-8"))
            # A hash can be renamed or moved: use the current manifest path, not stale cache path.
            doc["document_path"] = str(current_path)
            base = {
                k: doc[k]
                for k in (
                    "document_id",
                    "document_path",
                    "document_sha256",
                    "extracted_at_utc",
                )
            }
            if doc.get("error"):
                errors.append({"path": doc["document_path"], "error": doc["error"]})
                review_row(
                    doc, "document", "pdf", "document_error", evidence=doc["error"]
                )
            metas = []
            criterion_ids = set()
            for pp in doc["pages"]:
                pbase = base | {"page_number": pp["page_number"]}
                statuscounts[pp["extraction_status"]] += 1
                methods[pp["extraction_method"]] += 1
                flags.update(pp["flags"])
                page_meta = {
                    k: v
                    for k, v in pp.items()
                    if k not in {"words", "lines", "tables", "metadata", "criteria"}
                }
                emit("pages", pbase | page_meta)
                emit(
                    "pages_compatible",
                    pbase
                    | {
                        k: pp[k]
                        for k in ("text", "extraction_method", "extraction_status")
                    },
                )
                for i, w in enumerate(pp["words"], 1):
                    emit("words", pbase | {"word_index": i} | w)
                    counts["words"] += 1
                    counts["selected_words"] += int(w["selected"])
                for i, l in enumerate(pp["lines"], 1):
                    emit("lines", pbase | {"line_index": i} | l)
                for table in pp["tables"]:
                    counts["tables"] += 1
                    for i, row in enumerate(table["rows"], 1):
                        for j, cell in enumerate(row, 1):
                            emit(
                                "table_cells",
                                pbase
                                | {
                                    "table_number": table["table_number"],
                                    "row_number": i,
                                    "column_number": j,
                                    "table_bbox_pt": table["bbox_pt"],
                                    "method": table["method"],
                                }
                                | cell,
                            )
                            counts["table_cells"] += 1
                for m in pp["metadata"]:
                    emit("metadata_candidates", pbase | m)
                    metas.append(m)
                    counts["metadata_candidates"] += 1
                for c in pp["criteria"]:
                    emit("criterion_evidence", pbase | c)
                    criteria_rows.append(pbase | c)
                    criterion_ids.add(c["criterion_id"])
                    counts["criterion_candidates"] += 1
                row = pbase | {
                    "status": pp["extraction_status"],
                    "method": pp["extraction_method"],
                    "flags": pp["flags"],
                    "selected_words": pp.get("selected_quality", {}).get("words", 0),
                    "tables": len(pp["tables"]),
                    "ocr_error": pp.get("ocr_error") or pp.get("error"),
                }
                page_rows.append(row)
                actionable = (
                    pp["extraction_status"] in {"partial", "ocr_pending", "error"}
                    or ("ocr_low_median_confidence" in pp["flags"])
                    or (
                        "ocr_language_subset" in pp["flags"]
                        and pp["extraction_method"]
                        in {"ocr_tesseract", "native_plus_ocr"}
                    )
                )
                if actionable:
                    review_row(
                        doc,
                        "page",
                        str(pp["page_number"]),
                        ";".join(pp["flags"]) or pp["extraction_status"],
                        pp["page_number"],
                        evidence=pp.get("text", "")[:300],
                    )
            fields = consensus(metas)
            present = {r["field_name"] for r in fields}
            for f in fields:
                field_rows.append(base | f)
                counts["metadata_fields"] += 1
                counts["field_" + f["status"]] += 1
                if f["status"] != "single_candidate_unvalidated":
                    review_row(
                        doc,
                        "field",
                        f["field_name"],
                        f["status"],
                        f["page_number"],
                        f["bbox_pt"],
                        f["evidence_text"],
                        f["candidates"],
                    )
                else:
                    draw = (
                        int(
                            hashlib.sha256(
                                f"{doc['document_id']}:{f['field_name']}".encode()
                            ).hexdigest()[:8],
                            16,
                        )
                        / 2**32
                    )
                    if draw < args.review_sample_rate:
                        review_row(
                            doc,
                            "field_sample",
                            f["field_name"],
                            "deterministic_quality_sample",
                            f["page_number"],
                            f["bbox_pt"],
                            f["evidence_text"],
                            f["candidates"],
                        )
            for missing in REQUIRED:
                if missing not in present and not (
                    missing == "certificate_code" and "certificate_code_soy" in present
                ):
                    review_row(doc, "field", missing, "missing_candidate")
            doc_rows.append(
                base
                | {
                    "expected_pages": doc.get("document_page_count"),
                    "processed_pages": len(doc["pages"]),
                    "error": doc.get("error"),
                    "unique_criterion_ids": len(criterion_ids),
                    "criterion_ids": sorted(criterion_ids),
                    "metadata_fields": len(fields),
                    "complete_cache": doc["complete"],
                }
            )
    finally:
        for f in handles.values():
            f.close()
    for n, p in paths.items():
        os.replace(p, out / (n + ".jsonl"))
    basefields = ["document_id", "document_path", "document_sha256", "extracted_at_utc"]
    write_csv(
        out / "documents.csv",
        doc_rows,
        basefields
        + [
            "expected_pages",
            "processed_pages",
            "error",
            "unique_criterion_ids",
            "criterion_ids",
            "metadata_fields",
            "complete_cache",
        ],
    )
    write_csv(
        out / "page_quality.csv",
        page_rows,
        basefields
        + [
            "page_number",
            "status",
            "method",
            "flags",
            "selected_words",
            "tables",
            "ocr_error",
        ],
    )
    write_csv(
        out / "metadata_fields.csv",
        field_rows,
        basefields
        + [
            "field_name",
            "status",
            "value_raw",
            "value_normalized",
            "value_numeric",
            "candidate_count",
            "distinct_values",
            "page_number",
            "bbox_pt",
            "evidence_text",
            "candidates",
        ],
    )
    write_csv(
        out / "criterion_evidence.csv",
        criteria_rows,
        basefields
        + [
            "page_number",
            "criterion_id",
            "indicator_id",
            "bbox_pt",
            "evidence_text",
            "source_extraction_method",
            "evidence_kind",
            "validation_status",
        ],
    )
    # Never overwrite manually entered adjudications. A review queue is a view;
    # decisions are a separate persistent user file.
    decisionfile = out / "review_decisions.csv"
    if not decisionfile.exists():
        write_csv(
            decisionfile,
            [],
            ["review_id", "decision", "corrected_value", "reviewer", "notes"],
        )
    decisions = {}
    decision_issues = []
    with decisionfile.open(encoding="utf-8-sig", newline="") as f:
        parsed = csv.DictReader(f)
        if parsed.fieldnames and "review_id" in parsed.fieldnames:
            for d in parsed:
                k = d.get("review_id", "")
                if not k:
                    continue
                dec = d.get("decision", "").strip().lower()
                if k in decisions:
                    decision_issues.append(
                        {"review_id": k, "issue": "duplicate_review_id"}
                    )
                    decisions[k] = None
                    continue
                if (
                    dec not in {"accept", "reject", "correct", "ambiguous"}
                    or not d.get("reviewer", "").strip()
                    or (dec == "correct" and not d.get("corrected_value", "").strip())
                ):
                    decision_issues.append(
                        {"review_id": k, "issue": "incomplete_or_invalid_decision"}
                    )
                    continue
                decisions[k] = d
        else:
            decision_issues.append(
                {"review_id": "", "issue": "invalid_decisions_header_preserved"}
            )
    ids = {r["review_id"] for r in review}
    for k in decisions.keys() - ids:
        decision_issues.append(
            {"review_id": k, "issue": "not_in_current_queue_preserved"}
        )
    for r in review:
        d = decisions.get(r["review_id"]) or {}
        r.update(
            review_status="decision_recorded" if d else "pending",
            human_decision=d.get("decision", ""),
            human_corrected_value=d.get("corrected_value", ""),
            reviewer=d.get("reviewer", ""),
            review_notes=d.get("notes", ""),
        )
    write_csv(
        out / "review_queue.csv",
        review,
        [
            "review_id",
            "document_id",
            "document_path",
            "review_kind",
            "field_or_page",
            "reason",
            "page_number",
            "bbox_pt",
            "evidence_text",
            "candidates",
            "review_status",
            "human_decision",
            "human_corrected_value",
            "reviewer",
            "review_notes",
        ],
    )
    write_csv(
        out / "review_decision_issues.csv", decision_issues, ["review_id", "issue"]
    )
    summary = {
        "version": VERSION,
        "configuration": config,
        "physical_pdfs": len(files),
        "unique_pdf_hashes": len(bysha),
        "selected_unique_pdfs": len(selected),
        "cache_hits": cached,
        "document_errors": errors,
        "expected_pages_selected": sum(d["expected_pages"] or 0 for d in doc_rows),
        "processed_pages": sum(statuscounts.values()),
        "page_status": dict(statuscounts),
        "extraction_methods": dict(methods),
        "flags": dict(flags),
        "counts": dict(counts),
        "review_queue": dict(Counter(r["review_kind"] for r in review)),
        "review_status": dict(Counter(r["review_status"] for r in review)),
        "review_decision_issues": len(decision_issues),
        "accuracy": "not_measured_against_adjudicated_reference",
        "partial_pilot": bool(len(selected) < len(bysha) or args.max_pages),
        "created_at_utc": now(),
    }
    dump_atomic(out / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 1 if errors or statuscounts["error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
