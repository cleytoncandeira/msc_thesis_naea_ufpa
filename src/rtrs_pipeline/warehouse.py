"""Load local CSV artifacts into DuckDB, check relationships and publish an offline snapshot."""

import json
from pathlib import Path

import duckdb

from . import analysis, companies, score_audit, semantic

TABLES = {
    "blocks": "blocks/blocks",
    "identity_labels": "cells/blocks",
    "evidence": "cells/evidence",
    "cell_sources": "cells/sources",
    "signals": "signals/positions",
    "mentions": "context/mentions",
    "candidates": "events/candidates",
    "indicator_links": "events/indicators",
    "register_pages": "events/register_pages",
    "registers": "registers/register_rows",
    "matches": "registers/link_candidates",
    "quality_flags": "cells/review",
    "coverage_review": "blocks/review",
    "identity_sources": "identity/sources",
    "register_review": "registers/page_review",
}


SCHEMA = {
    "blocks": [
        "document_id",
        "pdf",
        "block_id",
        "start_page",
        "last_code_page",
        "heading",
        "status",
        "normalized_span_sha256",
    ],
    "identity_labels": [
        "block_id",
        "pdf",
        "organization_candidate",
        "source",
        "hint_page",
        "hint_line",
        "date_raw",
        "certificate",
        "candidate_count",
        "missing_count",
    ],
    "evidence": [
        "block_id",
        "pdf",
        "criterion_id",
        "marker_page",
        "marker_line",
        "method",
        "candidate",
        "possible_continuation",
        "flags",
        "status",
    ],
    "cell_sources": [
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
    "signals": [
        "block_id",
        "pdf",
        "criterion_id",
        "marker_page",
        "marker_line",
        "group",
        "signals",
        "mentions",
        "unlinked_mentions",
        "flags",
        "decision",
    ],
    "mentions": [
        "block_id",
        "pdf",
        "criterion_id",
        "marker_page",
        "marker_line",
        "flags",
        "group_standard_hint",
        "source",
        "text_id",
        "sequence",
        "signal",
        "scope_hint",
        "prior_wording",
        "farm_hints",
        "segment",
        "reference_check",
    ],
    "candidates": [
        "candidate_id",
        "block_id",
        "pdf",
        "criterion_id",
        "marker_page",
        "wording_id",
        "sequence",
        "signal",
        "organization_candidate",
        "organization_source",
        "certificate",
        "date_raw",
        "date_check",
        "farm_hints",
        "scope_hint",
        "group_standard_hint",
        "reference_check",
        "indicators",
        "nearest_block_hint",
        "register_hint",
        "segment",
        "flags",
        "status",
        "wording_copies",
    ],
    "indicator_links": [
        "candidate_id",
        "block_id",
        "pdf",
        "criterion_id",
        "marker_page",
        "indicator",
        "explicit_levels",
        "nearest_block_pages",
        "same_pdf_register_pages",
        "link_status",
    ],
    "register_pages": [
        "document_id",
        "pdf",
        "page",
        "preceding_block_hint",
        "indicator_strings",
        "level_terms",
        "header_count",
    ],
    "registers": [
        "register_id",
        "pdf",
        "page",
        "preceding_block_hint",
        "table",
        "row",
        "last_row",
        "indicator_raw",
        "indicators",
        "level_terms",
        "description",
        "action_or_evidence",
        "section_hint",
        "scope_hint",
        "farm_heading_hint",
        "flags",
        "source_boxes",
        "wording_id",
    ],
    "matches": [
        "candidate_id",
        "indicator",
        "register_id",
        "pdf",
        "page",
        "check",
        "status",
        "options",
    ],
    "quality_flags": [
        "block_id",
        "pdf",
        "criterion_id",
        "marker_page",
        "marker_line",
        "method",
        "candidate",
        "possible_continuation",
        "flags",
        "status",
    ],
    "coverage_review": ["document_id", "pdf", "page", "reason"],
    "identity_sources": ["block_id", "page", "field", "value", "source_line"],
    "register_review": ["pdf", "page", "reason"],
}


def validate(db):
    for table, keys in [
        ("documents", "document_id"),
        ("blocks", "block_id"),
        ("registers", "register_id"),
        ("candidates", "candidate_id"),
        ("evidence", "block_id,criterion_id"),
        ("signals", "block_id,criterion_id"),
    ]:
        if db.execute(
            f"SELECT 1 FROM {table} GROUP BY {keys} HAVING count(*)>1 LIMIT 1"
        ).fetchone():
            raise ValueError("Duplicate key in " + table)
    for child, parent, keys in [
        ("blocks", "documents", "document_id"),
        ("evidence", "blocks", "block_id"),
        ("candidates", "evidence", "block_id,criterion_id"),
        ("matches", "registers", "register_id"),
        ("matches", "candidates", "candidate_id"),
        ("signals", "evidence", "block_id,criterion_id"),
        ("indicator_links", "candidates", "candidate_id"),
        ("blocks", "identity_labels", "block_id"),
        ("evidence", "signals", "block_id,criterion_id"),
    ]:
        if db.execute(
            f"SELECT 1 FROM {child} ANTI JOIN {parent} USING ({keys}) LIMIT 1"
        ).fetchone():
            raise ValueError(f"Orphan row {child} -> {parent}")
    if db.execute(
        "SELECT 1 FROM blocks LEFT JOIN evidence USING(block_id) GROUP BY block_id HAVING count(criterion_id)<>28 LIMIT 1"
    ).fetchone():
        raise ValueError("Expected 28 positions per complete block")


def build(root, stamp):
    with duckdb.connect(str(root / "rtrs.duckdb")) as db:
        db.execute(
            "CREATE TABLE documents(document_id VARCHAR PRIMARY KEY,pdf VARCHAR,pages INTEGER)"
        )
        docs = {}
        with (root / "pages.jsonl").open(encoding="utf-8-sig") as f:
            for line in f:
                p = json.loads(line)
                docs.setdefault(
                    p["document_id"],
                    [p["document_path"].replace(chr(92), "/").split("/")[-1], 0],
                )[1] += 1
        db.executemany(
            "INSERT INTO documents VALUES (?,?,?)", [(k, *v) for k, v in docs.items()]
        )
        for name, path in TABLES.items():
            f = root / ("audit_" + path + ".csv")
            if not f.stat().st_size:
                columns = ", ".join(f'"{col}" VARCHAR' for col in SCHEMA[name])
                db.execute(f"CREATE TABLE {name} ({columns})")
                continue
            db.execute(
                f"""CREATE TABLE {name} AS SELECT * FROM read_csv(?,header=true,delim=',',quote='"',escape='"',all_varchar=true,sample_size=-1)""",
                [str(f)],
            )
        for name, expected in SCHEMA.items():
            actual = [r[0] for r in db.execute(f"DESCRIBE {name}").fetchall()]
            if actual != expected:
                raise ValueError(f"Schema mismatch {name}: {actual}")
        validate(db)
        db.execute("""CREATE VIEW coverage AS SELECT d.document_id,d.pdf,d.pages,count(distinct b.block_id) AS blocks,
          count(e.criterion_id) AS positions,count(e.candidate) AS extracted FROM documents d LEFT JOIN blocks b USING(document_id)
          LEFT JOIN evidence e USING(block_id) GROUP BY ALL""")
        db.execute("""CREATE VIEW event_review AS SELECT c.candidate_id,c.block_id,c.criterion_id,c.segment,m.indicator,
                 m.register_id,m."check" AS link_check,r.description,r.action_or_evidence
                 FROM candidates c LEFT JOIN matches m USING(candidate_id) LEFT JOIN registers r USING(register_id)""")
        companies.build(db, root)
        companies.registry(db, root)
        score_audit.build(db, root)
        analysis.build(db, root)
        semantic.build(db, root)
        counts = {
            name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for (name,) in db.execute("SHOW TABLES").fetchall()
        }
        page = dashboard(db, stamp)
    (root / "counts.json").write_text(json.dumps(counts, indent=2), encoding="utf8")
    (root / "Observatorio_RTRS.html").write_text(page, encoding="utf8")


def dashboard(db, stamp):
    """Recreate the offline explorer from an existing warehouse without writes."""
    company_data = {
        name: db.execute("SELECT * FROM " + name + " ORDER BY 1,2").fetchall()
        for name in (
            "company_stats",
            "company_criteria",
            "historical_companies",
            "historical_rows",
            "org_map",
        )
    }
    company_data["versions"] = db.sql(
        "select * from score_readiness order by block_id"
    ).fetchall()
    company_data["results"] = db.sql(
        "select r.block_id,r.criterion_id,r.status,r.reason,r.stage,r.origin,case when r.origin<>'original' then r.passage end,r.version_hint,r.possible_blank from results r order by 1,2"
    ).fetchall()
    company_data["severity"] = db.execute(
        "select severity,sum(register_rows) from nc_summary group by 1 order by 2 desc"
    ).fetchall()
    company_data["validated"] = db.execute(
        "select * from entity_scores order by 1"
    ).fetchall()
    company_data["screen"] = db.sql(
        "select block_id,indicator,criterion_id,marker_page,candidate_mentions,finding_mentions from indicator_screen where candidate_mentions>0 order by block_id,indicator"
    ).fetchall()
    company_data["version_lines"] = db.sql(
        "select block_id,source_lines from block_version"
    ).fetchall()
    queries = [
        "SELECT pdf,pages,blocks,positions,extracted FROM coverage ORDER BY pages DESC",
        "SELECT b.pdf,b.block_id,b.start_page,b.last_code_page,i.organization_candidate,i.date_raw,i.certificate,i.source,i.candidate_count FROM blocks b JOIN identity_labels i USING(block_id)",
        'SELECT e.block_id,e.criterion_id,e.marker_page,e.candidate,e.flags,e.possible_continuation,s."group" FROM evidence e JOIN signals s USING(block_id,criterion_id)',
        "SELECT block_id,criterion_id,marker_page,segment,indicators,farm_hints,signal,candidate_id FROM candidates",
        "SELECT pdf,page,indicator_raw,level_terms,description,action_or_evidence,scope_hint,farm_heading_hint,register_id,flags FROM registers",
        'SELECT candidate_id,register_id,indicator,"check" FROM matches',
    ]
    data = [db.execute(q).fetchall() for q in queries]
    payload = json.dumps(
        [stamp, *data, company_data], ensure_ascii=False, separators=(",", ":")
    ).replace("<", r"\u003c")
    html = Path(__file__).with_name("dashboard.html").read_text(encoding="utf8")
    return html.replace("__DATA__", payload)
