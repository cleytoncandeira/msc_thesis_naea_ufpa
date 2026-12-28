"""Bounded search within a single normative block. No scoring or file I/O."""

import re
from collections import defaultdict

from .domain import norm
from .evidence_review import question_bank, sentences
from .page_verify import compact

# Only section headings and audit metadata. Do not pick up next-audit dates.
HEADER = re.compile(
    r"(?:resultados? da |detalhes? gera(?:l|is) da |informacoes gerais da |data (?:da )?|tipo (?:da |de )?|tipo da auditoria: ?|natureza da auditoria: ?)(?:(?:primeira|segunda|terceira|quarta|\d[a.o]?) )?(?:auditoria )?(?:de )?(recertificacao|re-certificacao|certificacao inicial|inicial|principal|monitoramento|vigilancia|manutencao|acompanhamento)\b(?! de admissao)"
)


def audit_type(pages, start, end):
    found = {}
    for n in range(start, end + 1):
        s = norm(pages[n - 1])
        for m in HEADER.finditer(s):
            if (
                re.match(
                    r" (?:vigilancia|re-certificacao|principal|monitoramento)\b",
                    s[m.end() :],
                )
                or "auditoria" not in m[0]
                or "proxima" in s[max(0, m.start() - 12) : m.start()]
            ):
                continue
            value = m[1]
            kind = {
                "re-certificacao": "recertificacao",
                "certificacao inicial": "inicial",
            }.get(value, value)
            found[kind] = (n, m[0])
    if len(found) == 1:
        kind = next(iter(found))
        return kind, *found[kind]
    return (
        ("conflito" if found else "indefinido"),
        "",
        " | ".join(f"{n} {s}" for n, s in found.values()),
    )


def signal(text):
    s = norm(text)
    if re.search(
        r"nao (?:foi|foram) (?:evidenciad|identificad|verificad)\w* (?:a |o )?(?:pratica (?:da |de )?|ocorrencia de |remocao|desmatamento|trabalho infantil|discriminacao|uso de produtos proibidos)",
        s,
    ):
        return "contexto"
    if re.search(
        r"\b(?:nao (?:ha|houve|foram (?:verificadas|identificadas|constatadas)|foi (?:verificada|identificada|constatada))|sem|nenhuma) (?:\w+ ){0,2}(?:nao[- ]conformidade|nc|irregularidade)",
        s,
    ):
        return "sem_achado"
    if re.search(
        r"\b(?:corrigid\w*|sanad\w*|encerrad\w*|auditoria anterior|acao corretiva)\b", s
    ):
        return "historico"
    if re.search(
        r"\b(?:nao[- ]conformidades?|nc|nao (?:apresentou|possui|cumpr\w*|implementou|(?:foi|foram) (?:apresentad|evidenciad|implementad)\w*)|ausencia de (?:registro|controle|comprovante)\w*|em desacordo)\b",
        s,
    ):
        return "ressalva"
    if re.search(r"\b(?:nao|sem|nenhum\w*|exceto|caso|se houver)\b", s):
        return "contexto"
    if re.search(
        r"\b(?:evidenciad\w*|apresentad\w*|verificad\w*|comprovad\w*|possui|implementad\w*|demonstrad\w*)\b",
        s,
    ):
        return "afirmacao"
    return "mencao"


def pattern(text):
    # NFKD turns comunicação into comunicacao. Keep the stem of caça bounded.
    text = text.replace("caca", r"\bcaca") if "caca" in text.split("|") else text
    for word in ("idade", "anos", "uso", "epi", "meta"):
        text = re.sub(
            r"(^|\|)" + word + r"(?=\||$)",
            lambda m, word=word: m[1] + r"\b" + word + r"s?\b",
            text,
        )
    return re.compile(text)


def compile_bank(topics):
    rules = defaultdict(lambda: defaultdict(list))
    for (v, i), items in question_bank(topics).items():
        for name, q, (anchor, pat) in items:
            rules[v][pattern(anchor)].append((i, name, q, pattern(pat)))
    return rules


def locate_quote(needle, n, pages):
    if len(needle) < 15 or not 1 <= n <= len(pages):
        return ""
    if needle in pages[n - 1]:
        return str(n)
    if n < len(pages):
        if needle in pages[n]:
            return str(n + 1)
        if needle in pages[n - 1] + pages[n]:
            return f"{n}-{n + 1}"
    return ""


def index_block(block, pages):
    result = []
    for k, x in sorted(block.items()):
        for t, s in sentences(x):
            p = locate_quote(compact(t), int(x["marker_page"] or 0), pages)
            if p:
                result.append((k, p, t, s, signal(t)))
    return result


def scan(block, pages, rules):
    pool = index_block(block, pages)
    for anchor, specs in rules.items():
        subset = [r for r in pool if anchor.search(r[3])]
        for i, name, q, pat in specs:
            k = i.rsplit(".", 1)[0]
            direct = []
            cross = []
            primary = norm(block[k]["passage"])
            for r in subset:
                if not pat.search(r[3]):
                    continue
                if r[0] == k:
                    direct.append(r)
                elif r[3] not in primary:
                    cross.append(r)
            # Preserve all distinct sources, even if the first one is favorable.
            hits = direct + cross
            tension = any(
                a[0] != b[0]
                and a[3] != b[3]
                and a[4] == "ressalva"
                and b[4] == "afirmacao"
                for a in hits
                for b in hits
            )
            yield k, i, name, q, direct, cross, tension


def reason(row, metrics):
    if row["revised"] != "SE":
        return ""
    if "?" in row["sources"] or not row["passage"].strip():
        return "verificacao_tecnica"
    if row["basis"] == "divergência entre fontes" or metrics["tension"]:
        return "tensao_a_conferir"
    if row["basis"] == "registro exige vínculo temporal":
        return "vinculo_temporal"
    if not metrics["located"]:
        return "sem_pista_localizada"
    if not metrics["direct"]:
        return "somente_cruzada"
    if row["basis"].startswith("ressalva"):
        return "ressalva_a_conferir"
    return "insuficiente"


def reference(target, peers):
    if target["kind"] in {"indefinido", "conflito"}:
        return None, 0
    options = [
        x
        for x in peers
        if x["kind"] == target["kind"]
        and x["version"] == target["version"]
        and x["unit"] != target["unit"]
        and x["org_key"] != target["org_key"]
        and not set(x["pdfs"].split("|")) & set(target["pdfs"].split("|"))
        and (not target["certificate"] or target["certificate"] != x["certificate"])
        and x["verified"] == 28
        and x["direct"] > 0
    ]
    best = max(
        options, key=lambda x: (x["direct"], x["located"], x["unit"]), default=None
    )
    return best, len({x["unit"] for x in options})
