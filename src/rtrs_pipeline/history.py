import csv
import hashlib
import io
import subprocess
from pathlib import Path

from .domain import codes

ARCHIVE = "934b2da80e541ba7e265573e0333c5b1b18bbc2d:data/processed_data/brazil_rtrs_sentiment_analysis.csv"
BLOB = "967c88b0cdd0239fe4bcc4a976ef0bd547d72967"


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


def build(db):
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
