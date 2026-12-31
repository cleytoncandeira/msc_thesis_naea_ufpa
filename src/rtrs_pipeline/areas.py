"""Área total e área de soja declaradas no cabeçalho de cada relatório."""

import re

NUM = r"(\d[\d.,]*\d|\d)"
TOTAL = [rf"área total(?: da fazenda ?/ ?grupo| da propriedade)? ?\(ha\) ?: ?{NUM}"]
# Em ordem de preferência: o que será certificado vale mais que a área cultivada.
SOY = [
    rf"área (?:de soja )?a ser certificada ?\(ha\) ?: ?(?:soja ?:? ?)?{NUM}",
    rf"área de produção de soja atualizada ?\(ha\) ?: ?{NUM}",
    rf"área cultivada ?\(ha\) ?: ?(?:soja ?:? ?)?{NUM}",
]


def hectares(raw):
    """Aceita 91.461, 3.280,00, 18723,38 e 1,234.5."""
    s = raw.strip(".,")
    dot, comma = s.rfind("."), s.rfind(",")
    if dot >= 0 and comma >= 0:
        s = s.replace("." if comma > dot else ",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s) or s.count(",") > 1:
        s = s.replace(".", "").replace(",", "")
    return float(s.replace(",", "."))


# Data de auditoria que antecede o bloco de áreas, quando o relatório traz o histórico.
DATES = r"datas? (?:da|de) auditoria ?:(.{0,90}?)área total"


def declared(pages):
    """Uma linha por ano encontrado no documento; ano None quando o campo não traz data.

    Valores diferentes para o mesmo ano (ex.: vários membros do grupo) ficam nulos.
    """
    text = re.sub(r"\s+", " ", " ".join(pages))
    years = []
    for m in re.finditer(DATES, text, re.I):
        found = re.findall(r"20[12]\d", m[1])
        if found:
            years.append((m.end() - len("área total"), int(found[0])))

    def year_of(position):
        near = [y for end, y in years if 0 <= position - end <= 200]
        return near[-1] if near else None

    total, soy = {}, {}
    for pattern in TOTAL:
        for m in re.finditer(pattern, text, re.I):
            total.setdefault(year_of(m.start()), set()).add(hectares(m[1]))
    for pattern in SOY:  # o primeiro padrão que aparecer vale para o documento
        for m in re.finditer(pattern, text, re.I):
            soy.setdefault(year_of(m.start()), set()).add(hectares(m[1]))
        if soy:
            break
    out = []
    for year, values in soy.items():
        values -= {0.0}
        if len(values) != 1:
            continue
        value = values.pop()
        whole = total.get(year, set()) - {0.0}
        whole = whole.pop() if len(whole) == 1 else None
        if whole and value > whole * 1.02:
            continue
        out.append(dict(year=year, soy_ha=value, total_ha=whole))
    return out


def by_holder_year(rows, texts):
    """Junta os relatórios de cada titular: uma área por titular e ano de auditoria.

    rows: blocos de identity.csv analisados; texts: páginas de cada PDF pelo nome.
    Relatório com mais de um titular é ignorado, porque o campo é do documento.
    """
    pdfs = {}
    for r in rows:
        pdfs.setdefault(r["pdf"], []).append(r)
    found = {}
    for pdf, blocks in sorted(pdfs.items()):
        holders = {r["holder"] for r in blocks}
        if len(holders) != 1:
            continue
        holder = holders.pop()
        dated = [int(r["year"]) for r in blocks if r["year"]]
        for x in declared(texts[pdf]):
            year = x["year"] or (max(dated) if dated else None)
            if year:
                found.setdefault((holder, year), []).append((x["soy_ha"], x["total_ha"] or "", pdf))
    out = []
    for (holder, year), values in sorted(found.items()):
        soy, total, _ = max(values, key=lambda v: v[0])
        out.append(
            dict(
                holder=holder,
                year=year,
                soy_ha=soy,
                total_ha=total,
                values=" | ".join(sorted({f"{v[0]:g}" for v in values})),
                pdfs=" | ".join(sorted({v[2] for v in values})),
            )
        )
    return out


def territory(rows, places):
    """Soma por ano, estado e município.

    places: titular -> {(uf, município): nº de coordenadas citadas}. A área de um titular
    presente em vários municípios é repartida pelas coordenadas: é uma estimativa.
    Valor idêntico no mesmo ano em dois titulares conta uma vez (mesmo grupo, nomes diferentes).
    """
    merged = {}
    for r in rows:
        key = (int(r["year"]), float(r["soy_ha"]))
        item = merged.setdefault(key, {})
        for place, n in places.get(r["holder"], {}).items():
            item[place] = max(n, item.get(place, 0))
    years = {}
    for (year, soy), where in merged.items():
        y = years.setdefault(year, dict(ha=0.0, groups=0, unlocated=0.0, uf={}, mun={}))
        y["ha"] += soy
        y["groups"] += 1
        if not where:
            y["unlocated"] += soy
        whole = sum(where.values())
        for (uf, code), n in where.items():
            share = soy * n / whole
            y["uf"][uf] = y["uf"].get(uf, 0) + share
            y["mun"][code] = y["mun"].get(code, 0) + share
    return years
