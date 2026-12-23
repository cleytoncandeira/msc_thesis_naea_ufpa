"""Filtros de triagem do piloto e menções históricas, sem alterar decisões."""

import hashlib
import re

from .domain import norm
from .storage import write


def clean(text):
    return re.sub(r"\bd[' ]?a?\s*g\s*ua\b", "de agua", norm(text))


MAP = r"\bmapas?\b|cartograf|mapead"
WATER = r"cursos? de agua|hidrograf|rios\b"
RIP = r"ciliar|ripari|margens"
SPECIES = r"raras?\b|ameacad|em risco|extincao"
RECOVERY = r"recuper|restaura|recompos|regener"
PROHIBIT = r"proib|vedad|restri|nao (?:e |sao )?permitid"
TOPICS = {
    "mapa": [MAP],
    "vegetacao": [MAP, r"vegetacao nativa|mata nativa"],
    "agua": [MAP, WATER],
    "producao": [MAP, r"producao|cultiv|lavoura|agricola|produtiv"],
    "flora": [r"flora|vegetacao nativa|especies nativas"],
    "fauna": [r"fauna|vida silvestre"],
    "plano": [r"plano|programa"],
    "execucao": [r"execu|implement|andamento"],
    "monitoramento": [r"monitor|acompanh"],
    "especies": [SPECIES],
    "temporarias": [r"temporari|migratori"],
    "caca": [r"\bcaca\b", PROHIBIT],
    "coleta": [r"coleta", PROHIBIT],
    "cartografia": [MAP, WATER + "|nascente|hidric"],
    "rede": [
        r"todos os (?:cursos|rios)|toda a (?:rede|hidrografia)|totalidade dos cursos"
    ],
    "margens": [r"mata|vegetacao", RIP + "|rios"],
    "calendario": [r"calendario|cronograma|prazos"],
    "retirada": [RIP, r"remocao|retirada|supressao|desmatamento|removid|suprimid"],
}


def screen(code, key, vote, quote, absent, present):
    if vote == "incerto":
        return vote, "modelo_incerto"
    if not quote["principal"]:
        return "incerto", "apenas_apoio" if quote["cruzada"] else "sem_citacao"
    patterns = TOPICS[key].copy()
    if code == "5.2.2" and key != "retirada":
        patterns.append(RECOVERY)
    for line in re.split(r"(?<=[.!?])\s+", quote["principal"]):
        t = clean(line)
        if not all(re.search(p, t) for p in patterns):
            continue
        if key == "retirada":
            if (
                vote == "nao"
                and absent.search(t)
                and not present.search(absent.sub("", t))
            ):
                return vote, "negativa_ciliar"
            if vote == "sim" and present.search(t) and not absent.search(t):
                return vote, "retirada_citada"
            continue
        if vote == "nao":
            if re.search(
                r"\b(?:nao (?:ha|possui|existe|inclui|contem|abrange|foi implementado)|inexiste)\b",
                t,
            ) and not re.search(r"mencao|informacao|evidencia", t):
                return vote, "negativa_candidata"
            continue
        if not re.search(
            r"\b(?:sem|ausencia|incomplet\w*|nao (?:ha|possui|existe|inclui|contem|abrange|foi implementado))\b",
            t,
        ):
            return vote, "ancora_direta"
    return "incerto", "revisar_negativa" if vote == "nao" else "revisar_vinculo"


HEADER = [
    "block_id",
    "pdf",
    "page",
    "criterion",
    "indicator",
    "linkage",
    "finding",
    "correction",
    "closure",
    "repeated_text",
]


def mentions(tasks):
    seen = set()
    rows = []
    for p in tasks:
        k = p["block_id"], p["criterion"]
        if k in seen:
            continue
        seen.add(k)
        pieces = re.split(r"(?<=[.!?])\s+|\n(?=NC\b)", p["direct"])
        for j, piece in enumerate(pieces):
            t = clean(piece)
            if not re.search(r"\b(?:nc|nao[ -]conformidade)\b", t) or re.search(
                r"\b(?:sem|nenhuma|nao ha|nao houve|nao foi|nao foram|possivel|hipotese)\b.*?\b(?:nc|nao[ -]conformidade)\b|\?",
                t,
            ):
                continue
            if j + 1 < len(pieces) and re.match(
                r"^/? *correcao\s*:", norm(pieces[j + 1])
            ):
                piece += " " + pieces[j + 1]
            parts = re.split(
                r"/?\s*corre[cç]\u0327?[aã]\u0303?o\u0303?\s*:",
                piece,
                maxsplit=1,
                flags=re.IGNORECASE,
            )
            finding = parts[0].strip()
            t = clean(finding)
            codes = set(re.findall(r"(?<![\d.])\d\.\d+\.\d+(?!\d|\.\d)", t))
            code = next(iter(codes)) if len(codes) == 1 else ""
            link = "explicito" if code else "revisar"
            if not codes and p["criterion"] == "4.5":
                hints = [
                    i
                    for i, match in [
                        ("4.5.1", re.search(MAP, t) and re.search(WATER, t)),
                        ("4.5.2", "plano" in t and re.search("fauna|flora", t)),
                    ]
                    if match
                ]
                if len(hints) == 1:
                    code = hints[0]
                    link = "tematico_revisar"
            rows.append(
                {
                    **{k: p[k] for k in HEADER[:4]},
                    "indicator": code,
                    "linkage": link,
                    "finding": finding,
                    "correction": parts[1].strip() if len(parts) > 1 else "",
                    "closure": "revisar",
                    "repeated_text": hashlib.sha256(t.encode()).hexdigest(),
                }
            )
    return rows


def export_history(folder, tasks):
    write(folder / "pilot_nc_mentions.csv", mentions(tasks), HEADER)
