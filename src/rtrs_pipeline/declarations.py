"""O que o relatório declara sobre conversão (critério 4.4) e sobre fogo (indicador 4.2.1).

A matriz de critérios diz se o critério ficou demonstrado; aqui se lê apenas o que o texto afirma,
com a frase que decidiu a classe, para que uma pessoa possa conferir.
"""

import csv
import hashlib
import json
import re
import unicodedata

# classe -> rótulo, na ordem em que aparecem nas tabelas
CONVERSION = {
    "nega": "Declara que não houve conversão",
    "reconhece_antes": "Reconhece conversão anterior a jun/2016 ou sem data",
    "reconhece_depois": "Reconhece conversão após jun/2016",
    "nc": "Registra não conformidade",
    "lacuna": "Diz que não foi possível evidenciar",
    "generico": "Só afirma conformidade, sem descrever fatos",
    "sem_conclusao": "Descreve o método, sem concluir",
}
FIRE = {
    "nega": "Declara que não houve queima",
    "politica": "Só informa que queimar é proibido",
    "reconhece": "Reconhece queima",
    "nc": "Registra não conformidade sobre queima",
    "sem_conclusao": "Cita fogo, sem concluir",
    "sem_mencao": "Não menciona fogo",
}
# como as classes entram no confronto com o satélite
STANCE = {
    "nega": "nega",
    "reconhece_antes": "nega",
    "reconhece_depois": "reconhece",
    "reconhece": "reconhece",
    "nc": "reconhece",
    "politica": "afirma",
    "generico": "afirma",
    "lacuna": "nao_declara",
    "sem_conclusao": "nao_declara",
    "sem_mencao": "nao_declara",
}


# onde começa o critério seguinte, para completar o trecho cortado na quebra de página
NEXT = {
    "4.4": r"\b4\.5\b(?![.\d])|[Bb]iodiversidade d[ae] (?:fazenda|propriedade)",
    "4.2": r"\b4\.3\b(?![.\d])|\b4\.4\b(?![.\d])|[Ee]miss[oõ]es de gases",
}
FOOTER = (
    r"FoodChain ID[^.]{0,90}?www\.foodchainid\.com\S*|FoodChain ID Certifica[cç][aã]o(?: - Brasil)?"
    r"|P[aá]g(?:\.|ina)\s*\d+\s*(?:de|/)\s*\d*|FORM (?:IT|REG) [\w .-]{0,14}?(?:aprovado em \d\d/\d{4}|Revis[aã]o: \d+)"
    r"|Esquema de Certifica[cç][aã]o RTRS \d\d/\d{4}|Relat[oó]rio de Resumo P[uú]blico|Elaborado em:"
)


def pages(source):
    """(nome do PDF, página) -> texto, de pages.jsonl da extração."""
    out = {}
    with (source / "pages.jsonl").open(encoding="utf-8") as f:
        for line in f:
            x = json.loads(line)
            out[re.split(r"[/\\]", x["document_path"])[-1], x["page_number"]] = x["text"]
    return out


def complete(passage, sources, criterion, text_of, limit=3000):
    """O trecho extraído mais o que a página traz até o critério seguinte."""
    flat = " ".join(passage.split())
    added = []
    for pdf, page in re.findall(r"(\S+\.pdf) p\. (\d+)", sources):
        doc = " ".join(" ".join(text_of.get((pdf, int(page) + i), "") for i in range(3)).split())
        at = doc.find(flat[-60:])
        if at < 0:
            continue
        end = at + len(flat[-60:])
        stop = re.compile(NEXT[criterion]).search(doc, end, end + limit)
        if stop:
            more = " ".join(re.sub(FOOTER, " ", doc[end : stop.start()]).split())
            if more and more not in added:
                added.append(more)
    return " ".join([flat, *added])


def norm(text):
    s = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return " ".join(s.replace("‐", "-").split())


def sentences(text):
    """Frases sem repetição, na ordem do texto."""
    parts = re.split(r"(?<=[.;!?])\s+(?=\S)", " ".join(text.split()))
    return list(dict.fromkeys(p for p in parts if p.strip()))


def clauses(sentence):
    return re.split(r"\b(?:porem|entretanto|no entanto|contudo|mas|pero|sino)\b", norm(sentence))


NEG = r"\b(?:nao|sem|nenhum\w*|ausencia|tampouco|sin|no (?:se|hubo|hay|fue|existe))\b"
TERM = (
    r"(?:convers\w+|convertid\w+|convertera\w*|converteu|abertura\w*|abert[ao]s?\b|abriram|abriu|desmat\w+"
    r"|supress\w+|suprimi\w+|expans\w+|expandi\w+|limpeza\w*|limpiez\w+|incorporac\w+|remocao"
    r"|alterac\w+ d[oe] (?:uso|cobertura)|divergencia na vegetacao|desmonte|novas? (?:areas?|plantios?))"
)
FACT_VERB = r"(?:houve|houveram|ocorreu|ocorreram|hubo|tiveram|teve|foi realizad\w|foram realizad\w)"
FOUND = r"(?:identificad|detectad|constatad|verificad|evidenciad)\w+"
CHANGE = r"(?:expansao agricola|expansao de area|conversao|conversoes|abertura\w*|supressao|supressoes|desmatamento|remocao|limpezas?|alteracao do uso)"
# fórmulas de conformidade: contêm "não" ou termos de conversão sem afirmar fato algum
GENERIC = (
    r"(?:esta|estao|encontra\w*|estando)[^.;]{0,60}(?:em conformidade|regulares|dentro das exigencias|adequad)"
    r"[^.;]{0,60}|expansao do cultivo d[ae] soja e responsavel|demonstrar o cumprimento[^.;]*"
    r"|nao ha areas de plantio fora das exigencias[^.;,]*|aberturas indevidas|requisitos de expansao"
    r"|expansao de soja|expansao do cultivo"
)
OLD = r"(?:antes|anteriormente|anterior)\b[^.;]{0,30}?(?:200\d\b)|(?:em|no ano de) (?:19\d\d|200[0-8])\b"
UNKNOWN = (
    r"nao (?:foi|foram)(?: possivel)? (?:evidenciar|verificar)[^.;]{0,40}\bse\b"
    r"|nao conseguir (?:evidenciar|verificar) se"
    r"|nao (?:foi|foram) (?:apresentad\w+|verificad\w+|evidenciad\w+)[^.;]{0,80}(?:mapas? comparativ|estudo|levantamento)"
    r"|nao foi possivel (?:evidenciar|verificar) o levantamento"
)
# "não foi possível identificar que não houve" é afirmação, não lacuna
AFTER_2016 = (
    r"(?:apos|depois d[eo]|a partir de|posterior a)\s*(?:0?3\s*(?:de |/)\s*)?(?:(?:junho|julho|jun|0?6)\s*(?:de |/)?\s*)?(?:o ano de )?2016"
    r"|(?:conversao|abertura\w*|supressao|alteracao)[^.;]{0,60}\b(?:em|de \d\d/)\s*(?:201[7-9]|202\d)\b"
    r"|entre \d\d/2016 a"
)
BEFORE_2016 = (
    r"entre [^.;]{0,30}200[89][^.;]{0,30}2016|antes d[eo] (?:0?3\s*(?:de |/)\s*)?(?:(?:junho|jun|0?6)\s*(?:de |/)?\s*)?2016"
    r"|\b(?:em|ano de) (?:2009|201[0-5])\b|entre 12/2009 e"
)


def conversion_clause(c):
    """(tipo, período) do que uma oração afirma; None se nada."""
    if re.search(r"se houve ou nao", c) and not re.search(UNKNOWN, c):
        return None
    if re.search(UNKNOWN, c):
        return "lacuna", ""
    generic = bool(re.search(GENERIC, c))
    c = re.sub(GENERIC, " ", c)
    if re.search(rf"nao (?:estao|foram) (?:inserid|localizad)", c):
        c = re.sub(r"nao (?:estao|foram) (?:inserid|localizad)\w*[^.;]*", " ", c)
    negated = (
        re.search(rf"{NEG}[^.;]{{0,110}}?{TERM}", c)
        or re.search(rf"{CHANGE}[^.;,]{{0,60}}?\bnao (?:foi|foram|ficou) {FOUND}", c)
        or re.search(rf"(?:consolidad|antropizad)\w+[^.;]{{0,30}}(?:antes|anteriormente|desde)[^.;]{{0,30}}200[89]", c)
        or re.search(r"(?:utilizad|abert|estabelecid)\w+[^.;]{0,50}(?:antes|anteriormente)[^.;]{0,20}200[89]", c)
        or re.search(r"(?:feitas|abertas?) antes de 200\d", c)
    )
    fact = re.search(
        rf"\b{FACT_VERB}\b[^.;]{{0,70}}?{CHANGE}"
        rf"|{CHANGE}[^.;,]{{0,60}}?\b(?:ocorreu|ocorreram|(?:foi|foram) {FOUND})"
        rf"|(?:foi|foram) {FOUND}[^.;,]{{0,40}}?{CHANGE}"
        rf"|areas? (?:que )?(?:foram |foi )?(?:abertas?|desmatadas?|suprimidas?|convertidas?) (?:apos|entre|em 20)"
        rf"|areas? desmatadas|que tiveram abertura",
        c,
    )
    if fact and re.search(r"seringueira|plantio comercial", c):
        return None
    if fact and re.search(rf"{NEG}[^.;,]{{0,50}}?(?:{FACT_VERB}|{FOUND}|{CHANGE}|{TERM})", c[: fact.end()]):
        fact = None
    if fact and re.search(OLD, c) and not re.search(r"(?:apos|depois|entre)[^.;]{0,20}(?:2009|201\d)", c):
        return "nega", "2009"
    if fact:
        if re.search(BEFORE_2016, c):
            return "reconhece", "antes"
        return "reconhece", "depois" if re.search(AFTER_2016, c) else ""
    if negated:
        if re.search(r"2008|2009", c):
            return "nega", "2009"
        return "nega", "2016" if "2016" in c else ""
    return ("generico", "") if generic else None


METHOD = {
    "imagens_ou_mapas": r"imagens?\b|satelit\w+|\bmapas?\b|google earth|landsat|sentinel",
    "datas_das_imagens": r"(?:imagens?|mapas?|imagem)[^.;]{0,120}(?:19|20)\d\d",
    "sensor": r"landsat|land sat|sentinel|cbers|lant sat",
    "mapa_rtrs": r"mapas? (?:da )?rtrs|rtrs[^.;]{0,20}mapa|area vermelha|categoria [1-4]\b",
    "car": r"\bcars?\b|sicar|cadastro ambiental",
    "fonte_oficial": r"prodes|mapbiomas|ibama|embargo|\binpe\b|plataforma de alerta",
    "campo": r"visitas?\b|in loco|inspec\w+|a campo|de campo",
    "entrevista": r"entrevista",
    "autorizacao": r"autorizac\w+|autorizad\w+|licenca de supressao|\basv\b|\baef\b",
    "estudo_de_carbono": r"carbono",
}


def conversion(passage, verdict=""):
    """Classe, corte declarado, frase decisiva e o que o texto diz sobre a prova."""
    hits = []
    for s in sentences(passage):
        for c in clauses(s):
            found = conversion_clause(c)
            if found:
                hits.append((*found, s))

    def first(kind, when=None):
        return next((h for h in hits if h[0] == kind and (when is None or h[1] == when)), None)

    whole = norm(passage)
    method = {k: bool(re.search(p, whole)) for k, p in METHOD.items()}
    if verdict == "NC":
        label, hit = "nc", first("reconhece") or first("lacuna")
    elif first("reconhece", "depois"):
        label, hit = "reconhece_depois", first("reconhece", "depois")
    elif first("reconhece"):
        label, hit = "reconhece_antes", first("reconhece")
    elif first("lacuna"):
        label, hit = "lacuna", first("lacuna")
    elif first("nega"):
        label, hit = "nega", first("nega")
    elif first("generico"):
        label, hit = "generico", first("generico")
    else:
        label, hit = "sem_conclusao", None
    cuts = {h[1] for h in hits if h[0] == "nega"}
    extra = {}
    # conversão sem data e sem negação não diz se houve algo após o corte
    if label == "reconhece_antes" and not cuts and not first("reconhece", "antes"):
        extra["stance"] = "nao_declara"
    detail = "desde 2008/2009" if "2009" in cuts else "desde jun/2016" if "2016" in cuts else "sem data" if cuts else ""
    return dict(label=label, detail=detail if label == "nega" else "", sentence=hit[2] if hit else "", method=method, **extra)


FIRE_WORD = r"(?:queim\w+|\bfogo\b|quema\w*|fuego|incendi\w+)"
NOT_FIRE = (
    r"oleos?(?: lubrificantes?)?(?: diesel)?(?:,| e| ou|/)?\s*(?:usados?\s*/?\s*)?queimad\w*|queimad\w+ e lubrificantes"
    r"|lampadas? (?:fluorescentes )?queimad\w+|prevencao (?:e combate )?(?:a|de) incendios?|extintores? (?:de|contra) incendios?"
    r"|(?:brigada|combate)\w*[^.;]{0,30}incendi\w+|queima de combustive\w*"
)
BASIS = {
    "campo": r"visita|in loco|avaliacao visual|observac\w+|recorrida|vistoria|inspec\w+|a campo|de campo|nas infraestruturas",
    "relato": r"entrevist\w+|segundo |relat(?:o|ado)\b|informou|de acordo com os?\b|refiere",
    "satelite": r"focos? de calor|firms|\bfires\b|satelit\w+",
    "norma_ou_placa": r"proib\w+|permitid\w+|permite|politica|placas?\b|sinaliz\w+|senaliz\w+",
}


def fire(passage, verdict=""):
    """Classe, base declarada e frase decisiva sobre queima."""
    hits = []
    around = []
    for s in sentences(passage):
        for c in clauses(s):
            t = re.sub(NOT_FIRE, " ", c)
            if not re.search(FIRE_WORD, t):
                continue
            around.append(norm(s))
            denied = re.search(rf"{NEG}[^.;]{{0,130}}?{FIRE_WORD}", t) or re.search(
                rf"{FIRE_WORD}[^.;]{{0,80}}?\bnao (?:e|sao|foi|foram) (?:realizad|utilizad|usad|praticad|evidenciad|implementad|observad|permitid)",
                t,
            )
            if re.search(r"proib\w+[^.;]{0,40}(?:qualquer|queim|fogo)", t) and "nao " not in t:
                hits.append(("politica", s))
                continue
            happened = re.search(
                rf"(?:houve|ocorreu|ocorreram|registrad\w+|identificad\w+|detectad\w+)[^.;]{{0,60}}{FIRE_WORD}"
                rf"|{FIRE_WORD}[^.;]{{0,40}}(?:ocorreu|ocorreram|foi identificad|foi registrad)"
                r"|nao conform\w+[^.;]{0,80}(?:queima|4\.2\.1)",
                t,
            )
            if happened and not re.search(rf"{NEG}[^.;,]{{0,60}}?(?:houve|ocorr|registrad|identificad|detectad)", t):
                hits.append(("nc" if "nao conform" in happened.group(0) else "reconhece", s))
            elif denied:
                rule = re.search(r"permitid|se permite|proib", denied.group(0))
                hits.append(("politica" if rule else "nega", s))
            elif re.search(r"proib\w+", t):
                hits.append(("politica", s))
    basis = [k for k, p in BASIS.items() if any(re.search(p, a) for a in around)]
    for label in ("nc", "reconhece", "nega", "politica"):
        hit = next((h for h in hits if h[0] == label), None)
        if hit:
            return dict(label=label, detail=" + ".join(basis), sentence=hit[1])
    return dict(label="sem_conclusao" if around else "sem_mencao", detail="", sentence="")


# o que o relatório afirma sobre cada tema, para o confronto com o satélite
STANCES = ("nega", "afirma", "reconhece", "nao_declara")


def key(passage):
    return hashlib.sha256(re.sub(r"[^a-z0-9]", "", norm(passage)).encode()).hexdigest()[:12]


def _rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read(folder, text_of=()):
    """Uma linha por auditoria comparável e tema, a partir de matrix.csv e audits.csv.

    text_of: páginas da extração (ver pages); sem elas vale só o trecho do matrix.csv.
    """
    text_of = dict(text_of)
    audits = {
        r["unit"]: r
        for r in _rows(folder / "audits.csv")
        if r["tier"] == "comparável" and not r["duplicate_of"] and r["year"].isdigit()
    }
    out = []
    for r in _rows(folder / "matrix.csv"):
        if r["unit"] not in audits or r["criterion"] not in ("4.4", "4.2"):
            continue
        a = audits[r["unit"]]
        text = complete(r["passage"], r["sources"], r["criterion"], text_of)
        found = (conversion if r["criterion"] == "4.4" else fire)(text, r["status"] if r["criterion"] == "4.4" else "")
        out.append(
            dict(
                unit=r["unit"],
                holder=a["holder"],
                name=a["name"],
                year=int(a["year"]),
                version=a["version"],
                criterion=r["criterion"],
                label=found["label"],
                stance=found.get("stance", STANCE[found["label"]]),
                detail=found["detail"],
                sentence=found["sentence"],
                matrix_status=r["status"],
                matrix_reason=r["reason"],
                sources=r["sources"],
                passage=r["passage"],
                completed=len(text) - len(" ".join(r["passage"].split())),
                text=text,
                text_key=key(r["passage"]),
                method=found.get("method", {}),
            )
        )
    same = {}
    for r in out:
        same[r["criterion"], r["text_key"]] = same.get((r["criterion"], r["text_key"]), 0) + 1
    for r in out:
        r["repeated_in"] = same[r["criterion"], r["text_key"]] - 1
    return out
