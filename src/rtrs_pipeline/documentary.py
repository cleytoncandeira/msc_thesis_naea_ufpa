"""Cenário de evidência documental, com decisão de origem preservada."""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .analytics import balance
from .domain import norm
from .page_verify import compact, locate
from .storage import read, write

try:  # Só o build completo precisa do PyMuPDF; as regras funcionam sem ele.
    import fitz
except ImportError:
    fitz = None

# Conjuntos de fatos mínimos, por tema. Não certificam o atendimento integral.
FACT = {
    "3.2": [
        "disputa",
        "nao.{0,40}disputa",
        "tradicionais|indigenas",
        "entrevista",
        "mapa|matricula",
    ],
    "4.4": [
        "2009",
        "2016",
        "imagens|satelite",
        "nao.{0,40}(conversao|desmatamento)",
        "mapas",
    ],
    "1.1": ["leis|legisla", "atualiz", "consultoria|assessoria|sindicato|sistema"],
    "1.2": [
        "direito (ao|de) uso da terra",
        "matricul|escritura|contrato de arrend",
        "evidenci|demonstr|comprov",
    ],
    "1.3": ["diagnostic", "indicador", "meta", "monitor"],
    "2.1": [
        "trabalho (infantil|forcado)",
        "discrimin",
        "assedio",
        "nao (ha|foram|foi|exist)|nenhum",
    ],
    "2.2": ["contrato", "treinamento|capacitacao", "registro|assinad"],
    "2.3": [
        "treinamento",
        "epi|protecao individual",
        "primeiros socorros",
        "seguranca",
    ],
    "2.4": [
        "liberdade|livre",
        "sindica|associacao",
        "negociacao coletiva",
        "reunio|entrevist|codigo de conduta",
    ],
    "2.5": ["salario", "horas extras", "descanso", "registro|cartao"],
    "3.1": ["comunidade", "comunicacao|dialogo", "placa|mural", "telefon|email|e-mail"],
    "3.3": [
        "reclam|queixa",
        "dispon|caixa",
        "procedimento",
        "registro",
        "tratamento|resposta|tratativa",
    ],
    "3.4": [
        "vaga|emprego",
        "locais|local|regiao",
        "fornecedor|servicos locais",
        "capacit|treinamento",
    ],
    "4.1": [
        "avaliacao|diagnostico",
        "impacto",
        "ambiental",
        "social",
        "medidas|plano de acao",
    ],
    "4.2": ["residuo", "destinacao", "reciclag", "nao.{0,30}queima"],
    "4.3": [
        "combustivel|combustiveis",
        "monitor",
        "registro",
        "materia organica",
        "reducao",
    ],
    "4.5": [
        "mapa",
        "vegetacao nativa",
        "plano de (conservacao|preservacao)",
        "caca",
        "proibid",
    ],
    "5.1": ["agua", "monitor", "qualidade", "analise", "irrigacao"],
    "5.2": ["mapa|mapead", "ciliar|margens", "nao.{0,55}remocao", "nao.{0,50}drenad"],
    "5.3": ["erosao", "plantio direto", "rotacao", "materia organica", "analise"],
    "5.4": ["manejo integrado", "monitoramento", "pragas", "registro", "reducao"],
    "5.5": ["receituario", "armazenamento", "embalagens", "registros", "aplicacao"],
    "5.6": [
        "estocolmo",
        "roterda",
        "nao.{0,30}(utiliza|uso|usado)",
        "paraquat",
        "carbofuran|carbofurano",
    ],
    "5.7": [
        "controle biologico",
        "registr",
        "requisitos|legislacao",
        "aplicad|utilizad",
    ],
    "5.8": ["pragas", "invasoras", "contato|comunica", "embrapa|indea|mapa|agrodefesa"],
    "5.9": ["deriva", "vento", "umidade", "registro", "distancia"],
    "5.10": ["vizinh", "nao.{0,30}interferencia", "mapas|entrevista"],
    "5.11": [
        "sementes",
        "fontes legalmente conhecidas|licenciadas",
        "salvas|producao propria",
        "renasem|registradas",
    ],
}
RISK = r"\bncs?\b|nao conform|porem|entretanto|no entanto|exceto|ressalva|pendente|parcialmente|irregular|falta de|ausencia de|nao (?:foi |foram |ha |estao |sao |possui |se )?(?:apresent|evidenci|implant|comprov|registr|dispon|realiz|atend|mant|poss|control|monitor|cumpr|implement|assin|tem |exist|efetu)|nao ha (?:registro|contrato|plano)|devera|necessario|descumpr|insuficien"


def decide(k, text):
    s = re.sub(r"nao[- ]+conform", "nao conform", norm(text))
    if re.match(r"nao aplicavel[.,]", s) and not re.search("nao conform|\\bnc\\b", s):
        return "NA", "declaração de inaplicabilidade"
    for m in re.finditer(r"\b(?:nao conformidades?|ncs?)\b", s):
        left = s[max(0, m.start() - 65) : m.start()]
        right = s[m.end() : m.end() + 105]
        if re.search(
            r"nao (?:ha |foram |foi |houve )?[^.]{0,42}$|nenhuma|anterior|historico",
            left,
        ) or re.search("anterior|encerrad|sanada|corrigida", right):
            continue
        code = re.search(r"\b([1-5]\.\d+)\.\d+", right)
        if code and code[1] == k:
            return "NC", "achado com indicador explícito"
    if re.search(RISK, s) or re.search(
        r"nao (?:preve|impermeavel|foi verificada|ha (?:um|uma|nenhum) (?:contrato|destinacao|registro|plano)|estao|foram disponibiliz)|inadequad|desacordo|sem (?:contrato|registro)|nao existe|todavia|descobert|nao consta",
        s,
    ):
        return "SE", "ressalva ou negação a conferir"
    if k in FACT and all(re.search(p, s) for p in FACT[k]):
        return "C", "conjunto de fatos documentados"
    return "SE", "evidência parcial ou insuficiente"


def judge(k, status, control, src, pages, hints):
    """Classe de um critério de uma auditoria a partir dos trechos dos blocos."""
    votes = []
    refs = []
    for x in src:
        b = x["block_id"]
        needle = compact(x["passage"])
        ps = pages[b.split("#")[0]]
        ix = int(x["marker_page"] or 0) - 1
        found = (
            ix >= 0
            and len(needle) >= 20
            and needle in (ps[ix] + (ps[ix + 1] if ix + 1 < len(ps) else ""))
            and needle[:20] in ps[ix]
        )
        refs.append(
            x["pdf"]
            + " p. "
            + x["marker_page"]
            + (
                ("–" + str(ix + 2) if needle not in ps[ix] else "") + " ✓"
                if found
                else " ?"
            )
        )
        votes.append(
            decide(k, x["passage"])
            if found
            else ("SE", "trecho não confirmado na página")
        )
    reason = "origem preservada"
    if status == "U":
        status, reason = votes[0]
        if len({v[0] for v in votes}) > 1 or control in {
            "divergencia",
            "revisar_historico",
        }:
            status, reason = "SE", "divergência entre fontes"
        if status != "NC" and any(x["register_sources"] for x in src):
            status, reason = "SE", "registro exige vínculo temporal"
        if status == "C" and not hints["direto"]:
            status, reason = "SE", "sem componente direto"
    return status, reason, refs


def build(out, originals):
    units = {x["unit"]: x for x in read(out / "units.csv")}
    texts = {(r["block_id"], r["criterion_id"]): r for r in read(out / "semantic.csv")}
    components = defaultdict(Counter)
    for r in read(out / "component_review.csv"):
        components[r["block_id"], r["criterion"]][r["route"]] += 1
    base = read(out / "unit_criteria.csv")
    ids = {b.split("#")[0] for r in base for b in r["blocks"].split("|")}
    paths = locate(originals, ids)
    pages = {}
    for uid in ids:
        with fitz.open(paths[uid]) as doc:
            pages[uid] = [compact(p.get_text()) for p in doc]
    rows = []
    for r in base:
        k = r["criterion"]
        u = units[r["unit"]]
        src = [texts[b, k] for b in r["blocks"].split("|")]
        hints = Counter()
        for x in src:
            hints.update(components[x["block_id"], k])
        status, reason, refs = judge(k, r["status"], r["control"], src, pages, hints)
        rows.append(
            {
                "unit": r["unit"],
                "year": u["year"],
                "name": u["name"],
                "version": u["version"],
                "criterion": k,
                "original": r["status"],
                "status": status,
                "reason": reason,
                "direct": hints["direto"],
                "support": hints["apoio"],
                "sources": " | ".join(refs),
                "passage": "\n".join(dict.fromkeys(x["passage"] for x in src)),
                "findings": "\n".join(dict.fromkeys(x["findings"] for x in src)),
                "evidence_ids": r["evidence_ids"],
            }
        )
    if (
        len(rows) != len(units) * 28
        or len({(r["unit"], r["criterion"]) for r in rows}) != len(rows)
        or {r["status"] for r in rows} - {"C", "NC", "SE", "NA"}
    ):
        raise ValueError("Grade documental inválida")
    groups = defaultdict(list)
    for r in rows:
        for y in [r["year"], "Total"]:
            for c in [r["criterion"], "Todos"]:
                groups[y, c].append(r)
    scores = []
    for (y, c), g in sorted(groups.items()):
        old = balance(Counter(r["original"] for r in g))
        new = balance(Counter(r["status"] for r in g))
        scores.append(
            dict(
                year=y,
                criterion=c,
                original=old["score"],
                coverage_original=old["coverage"],
                **{k: new[k] for k in ("C", "NC", "SE", "NA", "points", "score")},
                explicit=balance(
                    Counter(r["status"] for r in g if r["status"] != "SE")
                )["score"],
            )
        )
    for name, items in [("documentary", rows), ("documentary_scores", scores)]:
        write(out / (name + ".csv"), items, list(items[0]))
    template = Path(__file__).with_name("documentary.html").read_text(encoding="utf8")
    (out / "Evidencia_RTRS.html").write_text(
        template.replace(
            "/*DATA*/",
            json.dumps([scores, rows], ensure_ascii=False).replace("<", "\\u003c"),
        ),
        encoding="utf8",
    )
    return Counter(x["status"] for x in rows)
