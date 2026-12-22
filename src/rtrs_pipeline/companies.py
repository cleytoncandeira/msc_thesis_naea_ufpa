"""Organization summaries. Keep historical scores separate from current NC signals."""

import csv, io, hashlib, re, subprocess
from pathlib import Path
from .audit_signals import fold
from .audit_blocks import codes

ARCHIVE = "934b2da80e541ba7e265573e0333c5b1b18bbc2d:data/processed_data/brazil_rtrs_sentiment_analysis.csv"
BLOB = "967c88b0cdd0239fe4bcc4a976ef0bd547d72967"


def org_key(name):
    s = fold(name or "").strip()
    if not re.search("[a-z]", s) or s.startswith("cnpj") or "endereco, incluindo" in s:
        return None
    return re.sub("[^a-z0-9]", "", s)


def archive():
    repo = Path(__file__).resolve().parents[2]
    local = repo / "data/history/brazil_rtrs_sentiment_analysis.csv"
    try:
        raw = (
            local.read_bytes()
            if local.exists()
            else subprocess.check_output(
                ["git", "show", ARCHIVE], cwd=repo, stderr=subprocess.DEVNULL
            )
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return []
    if (
        hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        != BLOB
    ):
        raise ValueError("Historical snapshot mismatch")
    result = []
    for x in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
        values = [int(x[c.replace(".", "_") + "_criteria"]) for c in codes]
        result.append(
            (
                int(x[""]),
                x["Organization"].strip().replace("\x93", "“"),
                x["Names"],
                int(x["Year"]),
                x["RegTag"],
                int(x["score_per_enterprise"]),
                sum(values),
                *values,
            )
        )
    return result


def build(db, root):
    data = archive()
    db.execute(
        "CREATE TABLE historical_rows (row_id INTEGER PRIMARY KEY, organization VARCHAR, enterprise VARCHAR, report_year INTEGER, certificate VARCHAR, original_score INTEGER, sum28 INTEGER, "
        + ",".join("c" + c.replace(".", "_") + " INTEGER" for c in codes)
        + ")"
    )
    if data:
        db.executemany(
            "INSERT INTO historical_rows VALUES (" + ",".join("?" * len(data[0])) + ")",
            data,
        )
    db.execute("""CREATE VIEW historical_companies AS SELECT organization,count(*) AS reports,
        min(report_year) AS first_year,max(report_year) AS last_year,round(avg(original_score),2) AS mean_original,
        round(avg(sum28),2) AS mean_sum28,min(sum28) AS min_sum28,max(sum28) AS max_sum28,
        count(*) filter(where sum28<>original_score) AS differences FROM historical_rows GROUP BY organization""")
    db.execute("CREATE TABLE org_map(block_id VARCHAR PRIMARY KEY,org_key VARCHAR)")
    db.executemany(
        "INSERT INTO org_map VALUES (?,?)",
        [
            (k, org_key(n))
            for k, n in db.sql(
                "select block_id, organization_candidate from identity_labels"
            ).fetchall()
        ],
    )
    db.execute("""CREATE VIEW company_stats AS WITH g AS (
        SELECT org_key,case when org_key is null then 'Sem identificação' else min(organization_candidate) end AS label,count(distinct i.pdf) AS pdfs,count(*) AS blocks,
        count(*) filter(where i.source='document_hint') AS indirect,
        sum(cast(i.candidate_count as integer))::INTEGER AS extracted,28*count(*) AS positions,
        count(distinct i.organization_candidate) AS spellings
        FROM identity_labels i JOIN org_map USING(block_id) GROUP BY org_key),
        s AS (SELECT org_key,count(*) AS mentions,count(distinct wording_id) AS distinct_wording,
        count(distinct criterion_id) AS criteria,count(distinct block_id) AS marked_blocks,
        count(*) filter(where signal='finding_language') AS findings
        FROM candidates JOIN org_map USING(block_id) GROUP BY org_key)
        SELECT g.*,coalesce(s.mentions,0) AS mentions,coalesce(s.distinct_wording,0) AS distinct_wording,
        coalesce(s.criteria,0) AS criteria,coalesce(s.marked_blocks,0) AS marked_blocks,coalesce(s.findings,0) AS findings
        FROM g LEFT JOIN s ON g.org_key IS NOT DISTINCT FROM s.org_key""")
    db.execute("""CREATE VIEW company_criteria AS SELECT org_key,e.criterion_id,count(*) AS positions,
        count(e.candidate) AS extracted,count(*) filter(where n>0) AS with_mentions,coalesce(sum(n),0)::INTEGER AS mentions
        FROM evidence e JOIN org_map USING(block_id) LEFT JOIN
        (SELECT block_id,criterion_id,count(*) n FROM candidates GROUP BY ALL) c USING(block_id,criterion_id)
        GROUP BY org_key,e.criterion_id""")
    result = {}
    for name in [
        "company_stats",
        "company_criteria",
        "historical_companies",
        "historical_rows",
        "org_map",
    ]:
        q = db.execute("SELECT * FROM " + name + " ORDER BY 1,2")
        rows = q.fetchall()
        with (root / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow([x[0] for x in q.description])
            w.writerows(rows)
        result[name] = rows
    assert sum(r[3] for r in result["company_stats"]) == len(result["org_map"])
    assert (
        sum(r[8] for r in result["company_stats"])
        == db.execute("select count(*) from candidates").fetchone()[0]
    )
    return result
