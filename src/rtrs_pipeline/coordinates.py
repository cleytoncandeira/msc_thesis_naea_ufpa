"""Coordenadas escritas no texto dos relatórios (graus-minutos-segundos ou decimais).

Cada ângulo é lido separadamente e depois pareado com o vizinho. No Brasil as faixas de
latitude (até 34°) e de longitude (34,8° a 74°) não se cruzam, então o próprio valor diz
qual é qual, mesmo quando o relatório omite o hemisfério.
"""

import re

LAT_MAX, LON_MIN, LON_MAX = 34.0, 34.8, 74.0

DMS = (
    r"(?<![\d.,])(?P<d>\d{1,2})\s*(?:[°º˚]|(?<=\d)o(?=\s*\d)|\.(?=\s?\d{1,2}\s?['’′]\s?\d))\s*(?P<m>\d{1,2})\s*[°º]?\s*['’′´]\s*"
    r"(?P<s>\d{1,2}(?:[.,]\s?\d(?:\s?\d(?!\d*\s*[°º˚o])){0,4})?)(?!\d)\s*[\"”″'’]{0,2}"
)
# decimal sem sinal, grau, hemisfério ou rótulo pode ser área: só vale com 5 casas ou mais
# e acompanhado de um ângulo inequívoco
DEC = r"(?<![\d.,])(?P<neg>[-–−]\s?)?(?P<v>\d{1,2}[.,]\d{3}\.\d{3}|\d{1,2}[.,]\d{3,15})(?!\d|[.,]\d)(?P<deg>\s*[°º˚])?"
ANGLE = re.compile(
    "(?:" + DMS.replace("?P<", "?P<a_") + "|" + DEC.replace("?P<", "?P<b_") + ")"
    r"(?:\s*(?P<h>(?i:sul\b|oeste\b|[SNWOL](?![A-Za-zÀ-ÿ]))))?"
)
FILLER = r"(?i:e|x|long(?:itude)?|lat(?:itude)?|coordenadas?)\b|[\s,;:/|.=&\-–]"
GAP = re.compile(rf"(?:{FILLER}){{0,14}}")
LABELLED = re.compile(r"(?i)\b(?:longitude|latitude)\b\s*:?\s*$")


def angles(text):
    """Ângulos do texto: início, fim, módulo, hemisfério, se é latitude e se é inequívoco."""
    for m in ANGLE.finditer(text):
        h = (m["h"] or "")[:1].upper()
        if m["a_d"]:
            minutes, seconds = int(m["a_m"]), float(m["a_s"].replace(",", ".").replace(" ", ""))
            if minutes >= 60 or seconds >= 60:
                continue
            value, sure = int(m["a_d"]) + minutes / 60 + seconds / 3600, True
        else:
            raw = m["b_v"].replace(",", ".")
            whole, *rest = raw.split(".")
            digits = "".join(rest)
            labelled = LABELLED.search(text[max(0, m.start() - 14) : m.start()])
            sure = bool(m["b_neg"] or m["b_deg"] or h or labelled)
            if not sure and (len(digits) < 5 or len(rest) > 1):
                continue
            if len(rest) > 1 and not m["b_neg"]:
                continue
            value = float(whole + "." + digits)
        if value <= LAT_MAX:
            lat = True
        elif LON_MIN <= value <= LON_MAX:
            lat = False
        else:
            continue
        # letra que contradiz a faixa (L, ou O numa latitude) indica leitura errada
        if h and h not in ("SN" if lat else "WO"):
            continue
        yield m.start(), m.end(), value, h, lat, sure


def joined(gap):
    """O texto entre os dois ângulos é só separador, ou um rótulo depois de um nome."""
    if GAP.fullmatch(gap):
        return True
    return len(gap) <= 45 and bool(LABELLED.search(gap)) and not re.search(r"\d", gap)


def same_row(gap):
    """Colunas de área ou o nome da fazenda entre os dois, como nas tabelas de unidades."""
    return len(gap) <= 70 and not re.search(r"[°º˚'’′\"”″]", gap)


def pairs(text, loose):
    """Pares de vizinhos latitude/longitude: o máximo de pares no empate, os de ângulos inequívocos e os mais juntos.

    Parear o primeiro que aparece juntaria a longitude de uma linha com a latitude da seguinte
    nas tabelas em que o nome da fazenda fica entre as duas. Sem `loose` só saem os colados.
    """
    found = list(angles(text))
    best = [(0, 0, 0, ())] * 2
    for a, b in zip(found, found[1:]):
        count, sure, gap, chosen = best[-2]
        options = [best[-1]]
        between = text[a[1] : b[0]]
        if a[4] != b[4] and (a[5] or b[5]) and (joined(between) or same_row(between)):
            both = sure + (a[5] and b[5])
            options.append((count + 1, both, gap - len(between), chosen + ((a, b),)))
        best.append(max(options, key=lambda o: o[:3]))
    return [(a, b) for a, b in best[-1][3] if loose or joined(text[a[1] : b[0]])]


def parse(text, box, loose=False):
    """Pontos (lon, lat, citação, contexto) dentro da caixa (oeste, sul, leste, norte).

    A leitura com `loose` alcança mais tabelas, mas erra mais: quem a usa deve confirmar o ponto.
    """
    text = " ".join(text.split())
    for first, second in pairs(text, loose):
        a, o = (first, second) if first[4] else (second, first)
        lat = a[2] if a[3] == "N" else -a[2]
        lon = -o[2]
        if box[0] < lon < box[2] and box[1] < lat < box[3]:
            yield (
                round(lon, 6),
                round(lat, 6),
                text[first[0] : second[1]].strip(),
                text[max(0, first[0] - 105) : first[0]],
            )
