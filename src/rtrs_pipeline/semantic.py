"""Auditable proposals at criterion level. Never propagate them to indicators."""

import hashlib
import re

from .domain import codes, norm
from .storage import read, write

TOPICS = {
    "1.1": "legislacao|leis aplicaveis|legislacion|legais|licenca ambiental",
    "1.2": "direitos? (?:legais?|de uso)|matricula|arrendamento|escritura|posse da terra",
    "1.3": "melhoria continua|mejora continua|plano de acao|indicadores de melhoria",
    "2.1": "trabalho (?:infantil|forcado|compulsorio|escravo)|discriminacao|assedio|trabajo infantil",
    "2.2": "contratos? de trabalho|carteira de trabalho|direitos e deveres|contratos? laborales",
    "2.3": "seguranca|saude ocupacional|epis?\\b|seguridad|pgrtr",
    "2.4": "sindica|negociacao coletiva|liberdade de associacao",
    "2.5": "salario|remuneracao|holerite|horas extras|jornada",
    "3.1": "comunicacao|dialogo|canais de contato|comunicacion",
    "3.2": "usuarios tradicionais|conflitos? de terra|disputas?|comunidades tradicionais",
    "3.3": "reclamac|queixa|ouvidoria|reclamos",
    "3.4": "vagas|emprego|fornecedores locais|mano de obra local",
    "4.1": "impactos?|avaliacao socioambiental",
    "4.2": "residuos?|poluicao|queimadas?|contaminacao",
    "4.3": "emissoes|combustiveis|combustivel|gases de efeito|carbono",
    "4.4": "expansao|desmatamento|conversao|supressao|expansion",
    "4.5": "biodiversidade|vegetacao nativa|reserva legal|habitat",
    "5.1": "agua|recursos hidricos|irrigacao",
    "5.2": "matas? ciliares?|vegetacao riparia|nascentes?|cursos de agua|preservacao permanente",
    "5.3": "solo|erosao|plantio direto|rotacao de culturas",
    "5.4": "manejo integrado|monitoramento de pragas|mip\\b|mic\\b",
    "5.5": "agroquimicos?|defensivos|embalagens|agrotoxicos",
    "5.6": "roterda|rotterdam|estocolmo|paraquat",
    "5.7": "biologic",
    "5.8": "pragas|invasoras?|surtos?",
    "5.9": "deriva|pulverizacao|distancia|areas povoadas",
    "5.10": "coexistencia|interferencia|sistemas de producao vizinh",
    "5.11": "sementes?|semillas?|renasem",
}
PROOF = re.compile(
    r"\b(?:evidenciad[oa]s?|verificad[oa]s?|verificou-se|demonstrad[oa]s?|constatad[oa]s?|apresentad[oa]s?|comprovad[oa]s?|se verifico|se verificaron|se evidencio|documentad[oa]s?)\b"
)
SOURCE = re.compile(
    r"\b(?:documentos?|documentacao|avaliacao documental|analise documental|entrevista\w*|vistoria\w*|inspecao|visita|notas? fiscais?|registros?|matriculas?|contratos?|mapas?|imagens?|laudos?|planilhas?|recibos?|holerites?|certificados?|licencas?|escrituras?|facturas?|avaliacao visual)\b"
)
RISK = re.compile(
    r"\b(?:maior parte|maioria|algumas?|parte das|nao|sem|nunca|no se|no hay|sin|ningun|nenhum\w*|irregular\w*|parcial\w*|insuficiente\w*|ausencia|falta|pendente\w*|inadequad\w*|devera\w*|necessita\w*|recomenda\w*|porem|exceto|salvo|contudo|mas|descumpri\w*|vencid\w*|proibid\w*|corrigir|corretiv\w*)\b"
)


def suggest(code, text, signal, origin):
    s = norm(text or "")
    if not s or s == "0":
        return "SE", "zero_ou_vazio", ""
    if origin != "original":
        return "U", "recuperacao_pendente", ""
    if signal == "na_candidato" and re.fullmatch(
        r"(?:criterio )?(?:nao aplicavel|nao se aplica|no aplica|not applicable|n/a)[.!]?(?: nao faz parte do escopo da certificacao[.]?)?",
        s,
    ):
        return "NA", "inaplicabilidade_explicita", text
    if (
        re.search(r"\b(?:auditoria|audit)\b.{0,32}\b20\d\d\b", s)
        and len(set(re.findall(r"\b20\d\d\b", s))) > 1
    ):
        return "U", "datas_multiplas", ""
    if signal in ("finding_language", "explicitly_open", "negativo_explicito"):
        if re.search(
            r"\b(?:encerrad\w*|fechad\w*|corrigid\w*|anterior|outr[ao]s?|hipotese|possivel|caso|risco|se houver|sanad\w*)\b",
            s,
        ):
            return "U", "contexto_temporal", ""
        refs = set(re.findall(r"(?<![\d.])([1-5]\.\d+)\.\d+\b", s))
        if refs and refs != {code}:
            return "U", "remissao", ""
        if (
            not refs
            and not re.search(TOPICS[code], s)
            and signal != "negativo_explicito"
        ):
            return "U", "escopo_incerto", ""
        return "NC", signal, text
    if signal != "indeterminado":
        return "U", signal, ""
    if RISK.search(s) or re.search(
        r"\b(?:no cumple|deixou de|precisa|pode haver|carece|nem todos|no fueron|no hay|no tiene|no existe|no cuenta|no fue)\b",
        s,
    ):
        return "U", "ressalva_ou_negacao", ""
    for sentence in re.split(r"(?<=[.!?;])\s+", text):
        v = norm(sentence)
        if (
            len(v) <= 600
            and re.search(TOPICS[code], v)
            and PROOF.search(v)
            and SOURCE.search(v)
            and not v.endswith((" de", " e", " para", " a", " o", " por", " da", " do"))
        ):
            return "C", "tema_verificacao_fonte", sentence
    return "U", "evidencia_inconclusiva", ""


def digest(block, criterion, origin, passage):
    return hashlib.sha256(
        "\x1f".join([block, criterion, origin, passage or ""]).encode()
    ).hexdigest()


def reviews(path, valid):
    out = {}
    if not path.exists():
        return out
    for row in read(path):
        if not any(row.get(k) for k in ("decision", "reviewer", "justification")):
            continue
        k = row["evidence_id"]
        if (
            k not in valid
            or k in out
            or row["decision"] not in ("C", "NC", "NA", "SE", "U")
            or not row["reviewer"].strip()
            or not row["justification"].strip()
        ):
            raise ValueError("Revisão de critério inválida, duplicada ou desatualizada")
        if valid[k] == "SE" and row["decision"] != "SE":
            raise ValueError("Corrija a evidência de origem antes de substituir SE")
        out[k] = (row["decision"], row["reviewer"], row["justification"])
    return out


def build(db, root):
    if set(TOPICS) != set(codes):
        raise ValueError("Catálogo incompleto")
    rows = []
    for b, c, s, t, o in db.execute(
        "select block_id,criterion_id,semantic_label,passage,origin from assessment order by 1,2"
    ).fetchall():
        rows.append((digest(b, c, o, t), b, c, *suggest(c, t, s, o)))
    valid = {r[0]: r[3] for r in rows}
    decisions = reviews(root / "reviews.csv", valid)
    db.execute(
        """create table proposals(evidence_id varchar primary key,block_id varchar,criterion_id varchar,proposal varchar,reason varchar,excerpt varchar,decision varchar,reviewer varchar,justification varchar)"""
    )
    db.execute("begin transaction")
    db.executemany(
        "insert into proposals values (?,?,?,?,?,?,?,?,?)",
        [(*r, *decisions.get(r[0], (None, None, None))) for r in rows],
    )
    db.execute("commit")
    db.execute("""create view results as select a.block_id,a.pdf,a.marker_page,a.criterion_id,a.org_key,a.version_hint,a.possible_blank,a.origin,
    p.evidence_id,p.proposal,p.reason,p.excerpt,p.decision,p.reviewer,p.justification,coalesce(p.decision,p.proposal) as status,
    case when p.decision is not null then 'revisao' when p.proposal='SE' then 'regra_SE' else 'triagem' end as stage,
    a.passage from assessment a join proposals p using(block_id,criterion_id)""")
    db.execute("""create view review_sample as select evidence_id, pdf,block_id,marker_page,criterion_id,origin,passage,decision,reviewer,justification
    from results qualify row_number() over(partition by proposal,criterion_id order by evidence_id)<=3""")
    db.execute(
        """create view review_check as select proposal,decision,count(*) as positions from results where decision is not null group by all"""
    )
    db.execute("""create view review_groups as select criterion_id,version_hint,origin,reason,
        sha256(passage) as text_id,count(*) as occurrences,count(distinct block_id) as blocks,
        count(distinct pdf) as documents,min(evidence_id) as example_id,passage
        from results where status='U' group by all""")
    db.execute("""create view nc_summary as select coalesce(scope_hint,'unknown') as scope_hint,
        case when level_terms in ('maior','menor') then level_terms when level_terms is null then 'indefinida' else 'mista' end as severity,
        count(*) as register_rows,count(distinct pdf) as documents,count(distinct wording_id) as distinct_wordings
        from registers group by all""")
    db.execute("""create view review_metrics as select proposal,count(*) as positions,
        count(decision) as reviewed,
        count(*) filter(where decision=proposal) as agreed,
        round(100.0*count(*) filter(where decision=proposal)/nullif(count(decision),0),2) as agreement_pct
        from results group by proposal""")
    db.execute("""create view pending_summary as
      select criterion_id,version_hint,reason,origin,count(*) as pending,count(passage) as with_text,
      count(distinct pdf) as documents from results where status='U' group by all""")
    for name, keys, where in [
        ("screen_blocks", "block_id,pdf,possible_blank,org_key,version_hint", ""),
        (
            "screen_companies",
            "org_key,version_hint",
            "where org_key is not null and not possible_blank",
        ),
        ("screen_criteria", "criterion_id,version_hint", "where not possible_blank"),
        (
            "screen_principles",
            "split_part(criterion_id,'.',1) as principle,version_hint",
            "where not possible_blank",
        ),
    ]:
        db.execute(f"""create view {name} as with x as (select {keys},count(*) as positions,count(distinct block_id) as blocks,
        count(*) filter(where decision is not null) as reviewed,
        count(*) filter(where status='C') as c,count(*) filter(where status='NC') as nc,count(*) filter(where status='SE') as se,
        count(*) filter(where status='NA') as na,count(*) filter(where status='U') as pending from results {where} group by all)
        select *,c+nc+se as evaluated,round(100.0*(positions-pending)/positions,2) as classified_pct,
        case when c+nc+se>0 then c-nc-se end as partial_balance,
        c-nc-se-pending as minimum,c-nc-se+pending as maximum,
        case when pending=0 and c+nc+se>0 then c-nc-se end as complete_balance,
        case when pending=0 and c+nc+se>0 then round(100.0*c/(c+nc+se),2) end as complete_pct from x""")
    if (
        db.execute("select count(*) from results").fetchone()[0] != len(rows)
        or db.execute(
            "select count(*) from screen_blocks where positions<>28 or c+nc+se+na+pending<>positions"
        ).fetchone()[0]
    ):
        raise ValueError("Falha na reconciliação do escore")
    for name in (
        "results",
        "review_sample",
        "review_check",
        "review_groups",
        "review_metrics",
        "nc_summary",
        "pending_summary",
        "screen_blocks",
        "screen_companies",
        "screen_criteria",
        "screen_principles",
    ):
        q = db.execute(
            "select * from "
            + name
            + (
                " order by occurrences desc,example_id"
                if name == "review_groups"
                else " order by all"
            )
        )
        fields = [x[0] for x in q.description]
        write(
            root / (name + ".csv"), (dict(zip(fields, r)) for r in q.fetchall()), fields
        )
    return db.execute(
        """select r.block_id,r.criterion_id,r.status,r.reason,r.stage,r.origin,case when r.origin<>'original' then r.passage end,r.version_hint,r.possible_blank from results r order by 1,2"""
    ).fetchall()
