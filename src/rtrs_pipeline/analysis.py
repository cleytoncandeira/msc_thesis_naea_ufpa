"""Screening, version strata and independently adjudicated scores."""

import re
from difflib import SequenceMatcher

from .audit_signals import NA, detect
from .domain import norm
from .storage import read, write


def role(name):
    s = norm(name or "")
    for pattern, label in [
        (r"\b(grupo|grupal)\b", "grupo"),
        (r"^fazendas?\b", "fazenda"),
        (r"\b(cooperativa|associacao|fundacao)\b", "coletiva"),
        (r"\b(consultoria|certificadora)\b", "servicos"),
        (r"\b(ltda|s[./ ]?a)\b", "sociedade"),
    ]:
        if re.search(pattern, s):
            return label
    return "indefinido"


def classify(text):
    if not text:
        return "sem_texto"
    signals = {m["signal"] for m in detect(text)}
    if len(signals) > 1:
        return "sinais_mistos"
    if signals:
        return next(iter(signals))
    s = norm(text)
    if NA.match(s):
        return "na_candidato"
    if re.match(
        r"^(?:cumplimiento[: ]+)?(?:criterio |requisito )?(?:nao (?:cumprido|atendido)|no cumple|not compliant)\b",
        s,
    ):
        return "negativo_explicito"
    if re.match(
        r"^(?:criterio |requisito )?(?:cumprido|atendido|cumple|compliant)(?:[.:;]|$)",
        s,
    ):
        return "positivo_explicito"
    return "indeterminado"


def validate(rows, allowed):
    seen = set()
    for row in rows:
        k = row["block_id"], row["indicator"]
        if (
            k in seen
            or k not in allowed
            or row["decision"] not in ("C", "NC", "NA", "U")
        ):
            raise ValueError(f"Decisão inválida, duplicada ou fora de escopo {k}")
        if (
            any(
                not (row.get(c) or "").strip()
                for c in ["reviewer", "source", "entity_id", "norm_confirmed"]
            )
            or row["norm_confirmed"] != "BR_SOJA_4.0"
        ):
            raise ValueError(f"Falta confirmar entidade, norma, fonte ou revisor {k}")
        seen.add(k)


def link(a, b):
    if min(len(a), len(b)) >= 9 and SequenceMatcher(None, a, b).ratio() >= 0.94:
        return "grafia_proxima"
    if min(len(a), len(b)) >= 9 and (a in b or b in a):
        return "nome_contido"
    return "revisar_vinculo"


def score(db):
    db.execute("""create view block_scores as with totals as (
      select r.block_id,min(a.entity_id) as entity_id,count(*) as reference_count,
      count(*) filter(where decision='C') as c,count(*) filter(where decision='NC') as nc,
      count(*) filter(where decision='NA') as na from review_indicators r left join adjudicated a using(block_id,indicator) group by 1)
      select *,reference_count-c-nc-na as pending,
      case when c+nc+na=reference_count and c+nc>0 then c-nc end as balance,
      case when c+nc+na=reference_count and c+nc>0 then round(100.0*c/(c+nc),2) end as compliance_pct from totals""")
    db.execute("""create view entity_scores as select entity_id,count(*) as complete_blocks,sum(c) as c,sum(nc) as nc,
      sum(balance) as balance,round(100.0*sum(c)/sum(c+nc),2) as compliance_pct
      from block_scores where balance is not null group by entity_id""")


def build(db, root):
    db.execute("""create table profiles as select r.*,i.date_raw,
    coalesce(cast(i.candidate_count as int)=0 and trim(coalesce(r.organization_candidate,''))='0'
    and nullif(trim(i.date_raw),'') is null,false) as possible_blank,
    cast(null as varchar) as role_hint from registry r join identity_labels i using(block_id)""")
    db.executemany(
        "update profiles set role_hint=? where block_id=?",
        [
            (role(n), b)
            for b, n in db.execute(
                "select block_id,organization_candidate from profiles"
            ).fetchall()
        ],
    )
    db.execute("""create table identity_pairs as with names as (
      select cert_key,org_key,min(organization_candidate) as label from profiles where cert_key is not null and org_key is not null group by all)
      select a.cert_key,a.org_key as key_a,a.label as label_a,b.org_key as key_b,b.label as label_b,cast(null as varchar) as link_hint
      from names a join names b on a.cert_key=b.cert_key and a.org_key<b.org_key""")
    db.create_function("identity_hint", link, ["VARCHAR", "VARCHAR"], "VARCHAR")
    db.execute("update identity_pairs set link_hint=identity_hint(key_a,key_b)")
    db.execute("""create view norm_scope as select p.block_id,p.pdf,p.possible_blank,p.org_key,p.role_hint,p.review,v.version_hint,v.source_lines,
    case when possible_blank then 'formulario_revisar' when version_hint in ('unknown','mixed') then 'versao_revisar'
    when version_hint='4.0' then 'referencia_4.0' else 'sem_equivalencia' end as scope_status
    from profiles p join block_version v using(block_id)""")
    db.execute("""create table assessment as select n.*,e.criterion_id,e.marker_page,
      case when e.candidate is not null then 'original' when g.suggestion_unvalidated is not null then g.rule else 'ausente' end as origin,
      coalesce(e.candidate,g.suggestion_unvalidated) as passage,cast(null as varchar) as semantic_label
      from norm_scope n join evidence e using(block_id) left join gap_review g using(block_id,criterion_id)""")
    db.create_function(
        "screen_passage", classify, ["VARCHAR"], "VARCHAR", null_handling="special"
    )
    db.execute("update assessment set semantic_label=screen_passage(passage)")
    db.execute("""create view version_matrix as select version_hint,scope_status,criterion_id,count(*) as positions,
      count(*) filter(where origin='original') as original_texts,count(*) filter(where origin='ausente') as missing,
      case when scope_status='referencia_4.0' then 'BR_SOJA_4.0:'||criterion_id end as reference_key
      from assessment group by all""")
    db.execute("""create view organization_screen as select org_key,version_hint,count(distinct block_id) as blocks,
    count(*) as positions,count(*) filter(where origin='original') as original_texts,
    count(*) filter(where origin not in ('original','ausente')) as suggestions,
    count(*) filter(where origin='ausente') as missing,
    count(*) filter(where origin='original' and semantic_label in ('finding_language','explicitly_open','negativo_explicito')) as flagged_positions,
    count(*) filter(where origin='original' and semantic_label='sinais_mistos') as mixed_signals
    from assessment where not possible_blank group by all""")
    db.execute("""create view review_indicators as select s.block_id,s.indicator,s.criterion_id,s.pdf,s.marker_page,s.status
    from indicator_screen s join norm_scope n using(block_id) where n.scope_status='referencia_4.0'""")
    allowed = set(
        db.execute("select block_id,indicator from review_indicators").fetchall()
    )
    fields = (
        "block_id indicator decision reviewer source entity_id norm_confirmed".split()
    )
    db.execute(
        "create table adjudicated(" + ",".join(k + " varchar" for k in fields) + ")"
    )
    path = root / "decisions.csv"
    rows = read(path) if path.exists() else []
    rows = [r for r in rows if any(r.get(k) for k in fields[2:])]
    validate(rows, allowed)
    if rows:
        db.executemany(
            "insert into adjudicated values (?,?,?,?,?,?,?)",
            [[r[k] for k in fields] for r in rows],
        )
        if db.execute(
            "select block_id from adjudicated group by 1 having count(distinct entity_id)>1"
        ).fetchall():
            raise ValueError("Mais de uma entidade no mesmo bloco")
    write(
        root / "decision_template.csv",
        [dict(block_id=b, indicator=i) for b, i in sorted(allowed)],
        fields,
    )
    score(db)
    if (
        db.execute("select count(*) from assessment").fetchone()
        != db.execute("select count(*) from evidence").fetchone()
    ):
        raise ValueError("Cardinalidade incorreta")
    for name in (
        "profiles",
        "identity_pairs",
        "version_matrix",
        "norm_scope",
        "assessment",
        "organization_screen",
        "review_indicators",
        "block_scores",
        "entity_scores",
    ):
        q = db.execute("select * from " + name + " order by all")
        write(
            root / (name + ".csv"),
            [dict(zip([c[0] for c in q.description], r)) for r in q.fetchall()],
            [c[0] for c in q.description],
        )
