"""Coordenadas escritas no texto dos relatórios (graus-minutos-segundos ou decimais)."""

import re

ANG = r"""(\d{1,3})\s*[°º]\s*(\d{1,2})\s*['’′]\s*(\d{1,2}(?:[.,]\s*\d(?:\s?\d){0,4})?)\s*["”″'’]{1,2}\s*([SWO])"""
SEP = r"\s*(?:[/,;]|e|longitude:?|latitude:?)?\s*"
DMS = re.compile(r"(?<!\d)" + ANG + SEP + ANG, re.IGNORECASE)
DEC = re.compile(
    r"(?<!\d)(-\d{1,2}[.,]\d{4,8})" + SEP + r"(-\d{1,2}[.,]\d{4,8})(?!\d)",
    re.IGNORECASE,
)


def angle(parts):
    d, m, s, _h = parts
    s = float(s.replace(",", ".").replace(" ", ""))
    if int(m) >= 60 or s >= 60:
        return None
    return -(int(d) + int(m) / 60 + s / 3600)


def parse(text, box):
    """Pontos (lon, lat, citação, contexto) dentro da caixa (oeste, sul, leste, norte)."""
    text = " ".join(text.split())
    for pat in (DMS, DEC):
        for m in pat.finditer(text):
            a = m.groups()
            if pat is DMS:
                if (a[3].upper() == "S") == (a[7].upper() == "S"):
                    continue
                lat, lon = angle(a[:4]), angle(a[4:])
                if a[3].upper() != "S":
                    lat, lon = lon, lat
                if None in (lat, lon):
                    continue
            else:
                lon, lat = sorted(float(v.replace(",", ".")) for v in a)
            if box[0] < lon < box[2] and box[1] < lat < box[3]:
                yield (
                    round(lon, 6),
                    round(lat, 6),
                    m[0],
                    text[max(0, m.start() - 105) : m.start()],
                )
