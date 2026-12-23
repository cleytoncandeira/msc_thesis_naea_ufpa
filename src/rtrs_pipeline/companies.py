"""Organization summaries. Keep historical scores separate from current NC signals."""

import csv
import re

from . import history
from .domain import fold


def org_key(name):
    s = fold(name or "").strip()
    if not re.search("[a-z]", s) or s.startswith("cnpj") or "endereco, incluindo" in s:
        return None
    return re.sub("[^a-z0-9]", "", s)


def build(db, root):
    history.build(db)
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


def registry(db, root):
    db.execute(
        """create table gap_review as select * from read_csv(?,header=true,all_varchar=true,delim=',',quote='"',escape='"')""",
        [str(root / "gaps.csv")],
    )
    db.execute(r"""create view registry as
    with keys as (select i.block_id,i.pdf,i.organization_candidate,i.source,i.certificate,m.org_key,
      regexp_replace(upper(translate(trim(i.certificate),'‐–','--')), '^SOJA:\s*','') as code
      from identity_labels i join org_map m using(block_id)),
    clean as (select *,case when regexp_full_match(code,'RTRS-[A-Z]+-AGR([/-][A-Z]+)*-[0-9]+') then replace(code,'/','-') end as cert_key from keys),
    refs as (select cert_key,count(distinct org_key) as names,min(org_key) as proposed from clean where cert_key is not null group by cert_key)
    select c.*,coalesce(names,0) as associated_names,
    case when names>1 then 'conflito'
         when org_key is null and names=1 then 'sugestao_certificado'
         when org_key is null then 'sem_nome'
         when cert_key is null then 'sem_codigo_padronizado'
         else 'associacao_observada' end as review,
    case when org_key is null and names=1 then proposed end as suggested_key
    from clean c left join refs using(cert_key)""")
    db.execute("""create view company_coverage as
    with r as (select org_key,count(distinct cert_key) as certificates,count(*) filter(where review='conflito') as conflicts from registry group by org_key),
    u as (select org_key,count(*) filter(where suggestion_unvalidated is not null) as proposed from gap_review join org_map using(block_id) group by org_key)
    select s.*,r.certificates,r.conflicts,coalesce(u.proposed,0) as suggested_texts,
    s.positions-s.extracted-coalesce(u.proposed,0) as pending,
    round(100*s.extracted/s.positions,2) as coverage_pct,
    round(100*(s.extracted+coalesce(u.proposed,0))/s.positions,2) as potential_pct
    from company_stats s join r on s.org_key is not distinct from r.org_key
    left join u on s.org_key is not distinct from u.org_key""")
    if (
        db.execute("select count(*) from registry").fetchone()
        != db.execute("select count(*) from blocks").fetchone()
        or db.execute("select count(*) from company_coverage where pending<0").fetchone()[0]
    ):
        raise ValueError("Cadastro inconsistente")
    for name in ("registry", "company_coverage"):
        q = db.execute("select * from " + name + " order by 1,2")
        with (root / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow([x[0] for x in q.description])
            w.writerows(q.fetchall())
