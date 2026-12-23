"""Audit scoring inputs separately from confirmed compliance."""

import csv
import json
import re
from collections import defaultdict

from .domain import fold

# Numeric indicator headings in Brazilian RTRS Soy 4.0, pages 6–48.
URL = "https://responsiblesoy.org/wp-content/uploads/2024/01/Interpretacao-Nacional-Brasileira-RTRS-Standard-Responsible-Soy-production-V4.0-22-2.pdf"
LIMITS = (
    (3, 1, 3),
    (10, 3, 8, 4, 9),
    (2, 4, 2, 3),
    (5, 5, 4, 2, 4),
    (5, 3, 4, 5, 5, 2, 2, 2, 5, 1, 2),
)
IDS = [
    f"{p}.{c}.{n}"
    for p, limits in enumerate(LIMITS, 1)
    for c, total in enumerate(limits, 1)
    for n in range(1, total + 1)
]


def version_hits(text):
    for raw in text.splitlines():
        s = fold(" ".join(raw.split()))
        for m in re.finditer(
            r"\b(?:soja|soy|soya)\b[^;]{0,52}?\bv(?:ersao|ersion)?[ .]*([234])[.,](\d)\b",
            s,
        ):
            if not re.search(
                r"milho|maiz|custodia|grupal|grupo|multi.?site|eu.red|nao.gmo", m[0]
            ):
                yield ".".join(m.groups()), raw.strip()


def versions(db, root):
    found = defaultdict(list)
    with (root / "pages.jsonl").open(encoding="utf-8-sig") as f:
        for line in f:
            p = json.loads(line)
            for v, s in version_hits(p["text"]):
                found[p["document_id"]].append((p["page_number"], v, s))
    prev = defaultdict(int)
    rows = []
    for d, k, start, end in db.sql(
        "select document_id,block_id,cast(start_page as int),cast(last_code_page as int) from blocks order by 1,3"
    ).fetchall():
        hits = [(n, v, s) for n, v, s in found[d] if prev[d] < n <= start]
        vs = sorted({v for _, v, _ in hits})
        rows.append(
            (
                k,
                vs[0] if len(vs) == 1 else "mixed" if vs else "unknown",
                " | ".join(f"p{n} {s}" for n, v, s in hits),
            )
        )
        prev[d] = end
    return rows


def build(db, root):
    db.execute(
        "create table indicator_catalog(indicator varchar primary key,criterion_id varchar,reference_url varchar)"
    )
    db.executemany(
        "insert into indicator_catalog values (?,?,?)",
        [(i, i.rsplit(".", 1)[0], URL) for i in IDS],
    )
    db.execute(
        "create table block_version(block_id varchar primary key,version_hint varchar,source_lines varchar)"
    )
    db.executemany("insert into block_version values (?,?,?)", versions(db, root))
    db.execute("""create view indicator_screen as
      with nc as (select c.block_id,l.indicator,count(distinct c.candidate_id) as mentions,
       count(distinct c.candidate_id) filter(where c.signal='finding_language') as findings
       from candidates c join indicator_links l using(candidate_id)
       where c.group_standard_hint='False' and c.criterion_id=split_part(l.indicator,'.',1)||'.'||split_part(l.indicator,'.',2)
       group by all)
      select b.block_id,b.pdf,v.version_hint,i.indicator,i.criterion_id,e.marker_page,
       e.candidate is not null as criterion_text,coalesce(nc.mentions,0) as candidate_mentions,
       coalesce(nc.findings,0) as finding_mentions,
       case when nc.mentions>0 then 'nc_review' when e.candidate is null then 'missing_text' else 'undetermined' end as status
       from blocks b join block_version v using(block_id) cross join indicator_catalog i
       join evidence e on e.block_id=b.block_id and e.criterion_id=i.criterion_id
       left join nc on nc.block_id=b.block_id and nc.indicator=i.indicator
       where v.version_hint='4.0'""")
    db.execute("""create view score_readiness as select b.block_id,b.pdf,v.version_hint,
       count(s.indicator) as reference_codes,count(*) filter(where s.status='nc_review') as flagged_codes,
       count(*) filter(where s.finding_mentions>0) as finding_codes,
       count(*) filter(where s.status='missing_text') as missing_codes
       from blocks b join block_version v using(block_id) left join indicator_screen s using(block_id)
       group by all""")
    for name in (
        "indicator_catalog",
        "block_version",
        "indicator_screen",
        "score_readiness",
    ):
        q = db.execute("select * from " + name + " order by 1,2")
        with (root / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow([x[0] for x in q.description])
            w.writerows(q.fetchall())
    return db.sql("select * from score_readiness order by block_id").fetchall()
