"""Lista as filiais pelo nome nas tabelas de unidades e diz quais têm localização.

A leitura do nome é heurística: pega o que vem escrito como "Fazenda X", "Sítio X" e afins nas
páginas de unidades. Fazendas listadas sem essa palavra ficam de fora.
"""

import csv
import json
import re
from collections import defaultdict

from . import branches, car, coordinates, corpus, municipal
from .domain import norm

HEADER = re.compile(
    r"(?i)nome\s+da\s+(?:fazenda|propriedade|unidade)|endere[çc]o\s+e\s+coordenadas|"
    r"coordenadas?\s+geogr|unidades\s+dentro\s+do\s+escopo|nombre\s+del\s+(?:campo|establecimiento)"
)
LINK = r"(?:(?:d[aeo]s?|e|D[AEO]S?|E) )?"
NAME = re.compile(
    r"\b(?:Fazendas?|FAZENDAS?|Faz\.|S[ií]tio|SÍTIO|Est[âa]ncia|ESTÂNCIA|Granja|GRANJA) "
    rf"({LINK}[A-ZÀ-Ý0-9][\wÀ-ÿ'’-]*(?: {LINK}(?:[A-ZÀ-Ý][\wÀ-ÿ'’-]*|[IVX]+\b|\d{{1,2}}\b)){{0,3}})"
)
NOT_NAMES = set(
    "nome localizacao coordenadas endereco area total produtor propriedade municipio estado soja "
    "producao auditada auditadas visitada visitadas amostra grupo".split()
)
NEAR = 220
# tabela numerada: "# | Nome da Fazenda | Produtor | ...", em que o nome dispensa a palavra "Fazenda"
NUMBERED = re.compile(r"(?:#|\bN[º°])\s+Nome\s+da\s+Fazenda")
ROW = re.compile(r"(?:^|\| )0?(\d{1,3})\.?(?: \| | )((?=[A-ZÀ-Ý]|s[ãa]o )[^|]{2,60}?)(?= \||$)")
SECTION = re.compile(
    r"(?:organismo|organizacao|escopo|controle|manutencao|cadeia de|processo|resultados|procedimentos|"
    r"consentimento|registros|decisao|dados|nome da organizacao|resumo|gerente|padrao|tipo de)\b"
)
UNNAMED = "Sem nome lido · posição"
PREFIX = re.compile(r"^(?:fazendas?|faz\.?|sitio|estancia|granja)\s+")
MEMBERS = re.compile(r"(?i)n[úu]mero\s+de\s+(?:membros|fazendas)[^\d]{0,60}?(\d{1,3})(?!\d)")
BROKEN = {"santa", "santo", "sao", "nossa", "nossa senhora", "nova", "boa"}


def trim(name, towns):
    """Tira o município que ficou grudado no nome, sem esvaziar o nome."""
    words = name.split()
    for size in range(min(4, len(words) - 1), 0, -1):
        if "".join(re.findall(r"[a-z]+", norm(" ".join(words[-size:])))) in towns:
            return " ".join(words[:-size])
    return name


AREA = re.compile(r"(?<![\w.,°º'’\"”-])(\d{1,3}(?:\.\d{3})+(?:,\s?\d+)?|\d{2,6}(?:,\s?\d+)?)(?![\d°º'’\"”]|\.\d)")
ROAD = re.compile(r"(?i)\b(?:br|mt|go|ms|ba|to|pi|ma|pr|mg|km)\W*$")


def areas_in(segment):
    """Números da linha que podem ser área em hectares; fora estradas, quilômetros e anos."""
    out = []
    for m in AREA.finditer(segment):
        if ROAD.search(segment[: m.start()]) or segment[m.end() :].lstrip().lower().startswith("km"):
            continue
        value = float(m[1].replace(".", "").replace(",", ".").replace(" ", ""))
        if 50 <= value <= 200000 and not (2000 <= value <= 2030 and value == int(value)):
            out.append(value)
    return out


def row_areas(text, names):
    """nome -> áreas escritas entre ele e o nome seguinte."""
    line = cells(text)
    at, found = 0, []
    for name in names:
        word = name.replace(" (nome cortado)", "")
        start = line.find(word, at)
        if start >= 0:
            found.append((start, start + len(word), name))
            at = start + len(word)
    return {
        name: areas_in(line[end : min(end + NEAR, found[i + 1][0] if i + 1 < len(found) else len(line))])
        for i, (_, end, name) in enumerate(found)
    }


def cells(text):
    """Junta a página numa linha, marcando com | onde havia outra célula ou linha."""
    return " ".join(re.sub(r"[ \t]{2,}|\s*\n\s*", " | ", text).split())


def numbered_rows(line, expected):
    """Linhas da tabela numerada na ordem 1, 2, 3...; devolve também o próximo número esperado."""
    rows = []
    for m in ROW.finditer(line):
        if int(m[1]) == expected:
            key = PREFIX.sub("", norm(m[2]))
            expected += 1
            # sumários e seções numeradas do relatório não são filiais
            if not SECTION.match(key):
                rows.append((m.start(2), m.end(2), PREFIX.sub("", m[2]) if m[2].islower() else m[2], key))
    return rows, expected


def read_page(text, towns=frozenset(), rows=None):
    """(nome, chave, coordenada ou None) de cada filial escrita na página.

    `rows` traz as linhas já achadas numa tabela numerada, no lugar da busca por "Fazenda X".
    """
    line = cells(text)
    points, at = [], 0
    for x, y, quote, _ in coordinates.parse(line, municipal.BRAZIL, loose=True):
        start = line.find(quote, at)
        if start >= 0:
            points.append((start, start + len(quote), (round(x, 4), round(y, 4))))
            at = start + 1
    if rows is None and not HEADER.search(text) and len(points) < 2:
        return []
    names = list(rows or ())
    for m in NAME.finditer(line) if rows is None else ():
        name = trim(m[1], towns)
        key = norm(name)
        if key.split()[0] not in NOT_NAMES:
            names.append((m.start(), m.end(), name + (" (nome cortado)" if key in BROKEN else ""), key))
    # numa tabela a coordenada vem sempre depois do nome, ou sempre antes: cada filial só pode
    # ficar com o que está do seu lado da linha, nunca com o da vizinha
    def side(after):
        out, total = {}, 0
        for i, (start, end, *_) in enumerate(names):
            if after:
                limit = names[i + 1][0] if i + 1 < len(names) else len(line)
                found = [(c - end, p) for c, _, p in points if end <= c < limit and c - end <= NEAR]
            else:
                limit = names[i - 1][1] if i else 0
                found = [(start - d, p) for c, d, p in points if limit <= c and d <= start and start - d <= NEAR]
            if found:
                gap, out[i] = min(found)
                total += gap
        return (len(out), -total), out

    # coordenada que envolve o nome (latitude acima, longitude abaixo) é da própria linha
    around = {
        i: next(p for c, d, p in points if c <= start <= d)
        for i, (start, *_) in enumerate(names)
        if any(c <= start <= d for c, d, _ in points)
    }
    taken = around if 2 * len(around) >= len(names) else {**max(side(True), side(False), key=lambda x: x[0])[1], **around}
    return [(name, key, taken.get(i)) for i, (_, _, name, key) in enumerate(names)]


def pages_of(identity, spans, pages):
    """Páginas de cada bloco: desde o bloco anterior; PDF de uma só auditoria vai inteiro."""
    last = defaultdict(int)
    for document, page in pages:
        last[document] = max(last[document], page)
    single = defaultdict(set)
    for unit, rows in corpus.units_of(identity.values()).items():
        for r in rows:
            single[r["document"]].add(unit)
    out, seen = {}, {}
    for block, (start, end) in sorted(spans.items(), key=lambda x: (x[0].split("#")[0], x[1])):
        document = block.split("#")[0]
        first = min(seen.get(document, 0) + 1, start)
        out[block] = range(first, end + 1)
        seen[document] = end
        if len(single[document]) == 1:
            out[block] = range(1, last[document] + 1)
    return out


def gather(sheets, numbered, towns):
    """chave do nome -> filial, lendo só as tabelas numeradas ou as menções "Fazenda X"."""
    farms, expected = {}, None
    for r, page, text in sheets:
        found = None
        if numbered:
            if NUMBERED.search(text):
                expected = 1
            if expected is None:
                continue
            found, expected = numbered_rows(cells(text), expected)
            if not found:
                continue
        read = read_page(text, towns, found)
        areas = row_areas(text, [name for name, *_ in read])
        for name, key, point in read:
            f = farms.setdefault(key, dict(name=name, report=f"{r['pdf']} p. {page}", point=None, areas=set()))
            f["point"] = f["point"] or point
            f["areas"].update(areas.get(name, ()))
    return farms


def unnamed(sheets):
    """Sem nenhum nome lido, cada posição citada nas páginas conta como uma unidade."""
    out = {}
    for r, page, text in sheets:
        for x, y, *_ in coordinates.parse(cells(text), municipal.BRAZIL, loose=True):
            out.setdefault(
                f"@{x:.3f},{y:.3f}",
                dict(name=f"{UNNAMED} {len(out) + 1}", report=f"{r['pdf']} p. {page}", point=(round(x, 4), round(y, 4)), areas=set()),
            )
    return out


def listed(identity, spans, pages, towns=frozenset()):
    """unit -> {chave do nome: filial}; guarda a primeira página e a coordenada, se houver.

    Sem nome lido valem, nesta ordem, as posições citadas e o próprio titular quando é uma fazenda.
    """
    ranges = pages_of(identity, spans, pages)
    out = {}
    for unit, rows in corpus.units_of(identity.values()).items():
        sheets = [(r, n, pages.get((r["document"], n), "")) for r in rows for n in ranges[r["block_id"]]]
        # uma tabela numerada pode listar só a amostra auditada: fica a leitura que localiza mais
        out[unit] = max(
            (gather(sheets, numbered, towns) for numbered in (True, False)),
            key=lambda farms: (sum(bool(f["point"]) for f in farms.values()), len(farms)),
        ) or unnamed(sheets)
        holder = PREFIX.sub("", norm(rows[0]["name"]))
        if not out[unit] and norm(rows[0]["name"]).startswith("fazenda ") and sheets:
            r, page, _ = sheets[0]
            out[unit] = {holder: dict(name=rows[0]["name"], report=f"{r['pdf']} p. {page}", point=None, areas=set())}
    return out


def declared(identity, spans, pages):
    """Número de membros que o próprio relatório informa, quando há um só valor."""
    ranges = pages_of(identity, spans, pages)
    out = {}
    for unit, rows in corpus.units_of(identity.values()).items():
        found = {
            int(n)
            for r in rows
            for page in ranges[r["block_id"]]
            for n in MEMBERS.findall(pages.get((r["document"], page), ""))
        }
        if len(found) == 1:
            out[unit] = found.pop()
    return out


def reason(rows):
    """Onde a auditoria saiu do funil; vazio quando ao menos uma filial tem imóvel."""
    if not rows:
        return "lista de unidades não identificada no relatório"
    if not any(r["coordinates"] for r in rows):
        return "filiais sem coordenada no relatório"
    if not any(r["car"] for r in rows):
        return "sem imóvel do CAR nas coordenadas"
    return ""


def coverage(rows, counts, audits, holders):
    """Por auditoria: membros declarados, nomes lidos, localizados e com imóvel do CAR."""
    by_audit = defaultdict(list)
    for r in rows:
        by_audit[r["unit"]].append(r)
    return sorted(
        (
            dict(
                group=holders[unit][1],
                certificate=holders[unit][0],
                year=year,
                declared_members=counts.get(unit, ""),
                names_read=len(by_audit[unit]),
                located=sum(bool(r["coordinates"]) for r in by_audit[unit]),
                with_car=sum(bool(r["car"]) for r in by_audit[unit]),
                reason=reason(by_audit[unit]),
            )
            for unit, year in audits.items()
        ),
        key=lambda r: (r["group"], r["year"]),
    )


def table(units, audits, verdicts, holders, sites, parcels, distance, join_km):
    """Uma linha por auditoria e filial citada, com o veredito do relatório que a ampara."""
    known = defaultdict(dict)
    for unit, farms in units.items():
        if unit in holders:
            for key, f in farms.items():
                if f["point"]:
                    known[holders[unit][0]].setdefault(key, f["point"])

    def near_site(point):
        near = sorted((float(distance(s["lon"], s["lat"], *point)), s["id"]) for s in sites)
        return near[0][1] if near and near[0][0] <= join_km else None

    out = []
    for unit, year in audits.items():
        holder, group = holders[unit]
        for key, f in units.get(unit, {}).items():
            point, origin = f["point"], "propria"
            if not point:
                point = known[holder].get(key)
                origin = "outra_auditoria" if point else "sem_coordenada"
            found = parcels.get(near_site(point)) if point else None
            row = dict(
                unit=unit,
                group=group,
                certificate=holder,
                year=year,
                farm=f["name"],
                report=f["report"],
                location=origin,
                coordinates=f"{point[1]:.4f}, {point[0]:.4f}" if point else "",
                car=found["code"] if found else "",
                area_check=branches.area_check(f["areas"], found["mapped_ha"]) if found else "",
                key=key,
                site=near_site(point) if point else None,
            )
            row["verdict_5_1"] = verdicts.get((unit, "5.1"), ("",))[0]
            for criterion, rule in car.RULES.items():
                label = criterion.replace(".", "_")
                value = car.signal(rule, year, [found]) if found else None
                row[f"verdict_{label}"] = verdicts.get((unit, criterion), ("",))[0]
                row[f"satellite_{label}"] = "" if value is None else value
            out.append(row)
    return sorted(out, key=lambda r: (r["group"], r["year"], r["farm"]))


def cases(rows, verdicts, sites):
    """Um caso de confronto por filial e critério, amparado pelo relatório da matriz."""
    by_id = {s["id"]: s for s in sites}
    out = []
    for r in rows:
        place = by_id.get(r["site"])
        for criterion in car.RULES:
            label = criterion.replace(".", "_")
            _, sources, _, passage = verdicts.get((r["unit"], criterion), ("", "", "", ""))
            value = r[f"satellite_{label}"]
            if not r["coordinates"]:
                evidence = "sem_coordenada"
            elif value == "":
                evidence = "sem_imovel"
            else:
                evidence = "sinal" if value >= car.RULES[criterion]["min"] else "sem_sinal"
            out.append(
                dict(
                    id=f"filial|{criterion}|{r['unit']}|{r['key']}",
                    farm=r["farm"],
                    group=r["group"],
                    criterion=criterion,
                    year=r["year"],
                    status=r[f"verdict_{label}"] or "nao_declara",
                    location="emprestada" if r["location"] == "outra_auditoria" else "propria",
                    evidence=evidence,
                    value=value or 0,
                    sources=sources,
                    passage=passage,
                    report=r["report"],
                    coordinates=r["coordinates"],
                    places=f"{place['mun']}/{place['uf']}" if place else "",
                    parcels=[r["car"]] if r["car"] else [],
                )
            )
    return out


def build(edition, source, identity, sites, parcels, distance, join_km, towns):
    with (edition / "full_review/versions.csv").open(encoding="utf-8-sig", newline="") as f:
        spans = {r["block_id"]: (int(r["start"]), int(r["end"])) for r in csv.DictReader(f)}
    pages = {}
    with (source / "pages.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            pages[r["document_id"], r["page_number"]] = r["text"]
    audits, verdicts, holders = car.corpus_verdicts(edition, source)
    units = listed(identity, spans, pages, towns)
    rows = table(units, audits, verdicts, holders, sites, parcels, distance, join_km)
    covered = coverage(rows, declared(identity, spans, pages), audits, holders)
    listed_cases = cases(rows, verdicts, sites)
    for r in rows:
        del r["key"], r["site"]
    return rows, covered, listed_cases
