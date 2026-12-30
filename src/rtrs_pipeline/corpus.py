"""Análise do acervo inteiro: resolve identidade por regra e classifica todos os blocos.

Não altera a edição de 118 auditorias. Reaproveita as regras documentais
(documentary.judge e second_read.specific) sobre os trechos já extraídos.
"""

import hashlib
import json
import re
import shutil
import subprocess
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from .areas import by_holder_year
from .documentary import judge
from .domain import codes, norm
from .findings import metrics, pct, plain, same_registers
from .organization_analysis import reconcile
from .page_verify import compact, locate
from .second_read import specific
from .storage import read, write

SCREEN = ("3.1", "4.0")
JUNK = re.compile(r"^(0|grupo endereco.*|cnpj.*|associacao control union.*|endereco.*)?$")
STOP = {"grupo", "de", "do", "da", "dos", "produtores", "ltda", "sa", "s", "a", "me", "e", "outros"}
MONTHS = "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split()


def code_key(raw):
    """Titular do certificado: família e número, sem sufixos de escopo (COC, CR, NGMO)."""
    s = unicodedata.normalize("NFKC", raw).upper()
    s = re.sub(r"[\u2010-\u2015\u2212]", "-", s)
    s = re.sub(r"^(RTRS-?)+", "", re.sub(r"\s+", "", s))
    family = re.match(r"[A-Z]+", s)
    number = re.search(r"\d{3,}", s)
    if not (family and number):
        return s
    return f"{family[0]}-{int(number[0]):04d}"


def name_key(raw):
    s = norm(raw)
    if JUNK.match(s):
        return ""
    words = re.findall(r"[a-z0-9]+", s.replace("s.a", "sa").replace("s/a", "sa"))
    return " ".join(w for w in words if w not in STOP)


def dates(raw):
    """(ano, dias e meses) do período auditado; vazio quando ambíguo."""
    s = norm(raw)
    years = set(re.findall(r"(?<!\d)(20[12]\d)(?!\d)", s))
    if not years:
        return "", ""
    if len(years) > 1:
        # Visitas em dois anos: vale o início, só se as datas completas estiverem em ordem.
        full = [
            (int(y), int(m), int(d))
            for d, m, y in re.findall(r"(\d{1,2})/(\d{1,2})/(20[12]\d)", s)
        ]
        if len(full) < 2 or full != sorted(full) or full[-1][0] - full[0][0] > 1:
            return "", ""
        years = {str(full[0][0])}
    for i, m in enumerate(MONTHS, 1):
        s = re.sub(rf"\b{m}\b", str(i), s)
    numbers = {int(n) for n in re.findall(r"(?<!\d)\d{1,2}(?!\d)", s)}
    return next(iter(years)), " ".join(map(str, sorted(numbers)))


LABEL = re.compile(r"^datas? (?:da|de) (?:auditoria|avaliacao)(?: de vigilancia)?\b ?:? ?(.*)$")


def cover_date(pages):
    """Data rotulada nas primeiras páginas; vazia se ausente ou divergente."""
    found = set()
    for text in pages[:6]:
        lines = [norm(x) for x in text.splitlines()]
        for i, line in enumerate(lines):
            m = LABEL.match(line)
            if m:
                when = dates(m[1] or " ".join(lines[i + 1 : i + 2]))
                if when[0]:
                    found.add(when)
    return next(iter(found)) if len(found) == 1 else ("", "")


# campos do próprio relatório, usados quando a leitura do bloco não bastou
DATED = re.compile(
    r"(?:datas? (?:da|de|das) (?:auditoria|avaliacao)|fechas? (?:de )?auditoria)(?: de (?:vigilancia|monitoramento))?"
    r" ?(?:\([^)]{0,40}\))? ?(?:de )?:? ?(\d.{0,45}?(?<!\d)20[12]\d(?!\d))"
)
STANDARD = re.compile(
    r"(?<!milho )responsavel(?: avaliacao ?:?)?(?: da rtrs)?[ _]?(?:versao|v\.?) ?:? ?_?(\d\.\d)"
)


def sections(spans, pages):
    """Texto que pertence a cada bloco: desde o fim do bloco anterior do mesmo PDF até o seu fim."""
    out, last = {}, {}
    for block, (start, end) in sorted(spans.items(), key=lambda x: (x[0].split("#")[0], x[1])):
        document = block.split("#")[0]
        if document not in pages:
            continue
        first = min(last.get(document, 0), start - 1)
        out[block] = norm(" ".join(pages[document][first:end]))
        last[document] = end
    return out


def standard(section, document):
    """Versão da norma da soja: campo "utilizados para a avaliação", senão a seção, senão o documento.

    Modelos que citam 3.1 e 4.0 ficam comparáveis de qualquer forma; vale a mais nova. Mistura com
    2.0 ou 3.0 fica como divergente.
    """
    declared = re.search(r"(?:utilizad[oa]s para a(?:valiacao)?|2\.1 padrao rtrs)(.{0,200})", section)
    for text in (declared[1] if declared else "", section, document):
        found = set(STANDARD.findall(text))
        if len(found) == 1:
            return found.pop()
        if found:
            usable = found & set(SCREEN)
            return max(usable) if usable and not found & {"2.0", "3.0"} else ""
    return ""


def section_field(rows, texts, documents=None):
    """Completa versão e data com o que o próprio relatório escreve; divergência fica como está."""
    for r in rows:
        text = texts.get(r["block_id"], "")
        if not r["year"]:
            # intervalo com ano final errado no relatório (ex.: 2019 a 2016): vale o início
            found = {
                d if (d := dates(x))[0] else dates(re.match(r".*?20[12]\d", x)[0])
                for x in DATED.findall(text)
            }
            if len({year for year, _ in found if year}) == 1:
                r["year"], r["days"] = max(found, key=lambda x: (len(x[1]), x[1]))
                r["date_rule"] = "campo_da_secao"
        if r["version"] not in SCREEN:
            # o resto do PDF só responde por quem não declarou nada e é posterior à norma 3.1:
            # auditorias antigas não podem herdar a versão de uma auditoria seguinte
            document = ""
            if r["version"] == "unknown" and r["year"] >= "2018":
                document = (documents or {}).get(r["block_id"].split("#")[0], "")
            r["version"] = standard(text, document) or r["version"]


def only(values):
    values = {v for v in values if v}
    return next(iter(values)) if len(values) == 1 else ""


def identify(mapping, profiles, covers=None, texts=None, documents=None):
    """Uma linha por bloco, com titular, data e a regra que os definiu."""
    rows = []
    for m in mapping:
        p = profiles[m["block_id"]]
        code = code_key(p["cert_key"]) if p["cert_key"] else ""
        name = p["organization_candidate"] if name_key(p["organization_candidate"]) else ""
        year, days = dates(p["date_raw"])
        rows.append(
            dict(
                block_id=m["block_id"],
                pdf=m["pdf"],
                document=m["block_id"].split("#")[0],
                previous=m["reason"],
                version=m["version"],
                name_raw=name,
                certificate=code,
                holder=code,
                holder_rule="certificado" if code else "",
                year=year,
                days=days,
                date_rule="bloco" if year else "",
            )
        )
    by_name = defaultdict(set)
    for r in rows:
        if r["certificate"] and r["name_raw"]:
            by_name[name_key(r["name_raw"])].add(r["certificate"])
    for r in rows:
        if not r["holder"] and r["name_raw"]:
            key = name_key(r["name_raw"])
            found = only(by_name.get(key, ()))
            r["holder"] = found or "nome:" + key
            r["holder_rule"] = "nome_de_um_unico_certificado" if found else "nome_normalizado"
    section_field(rows, texts or {}, documents)
    docs = defaultdict(list)
    for r in rows:
        docs[r["document"]].append(r)
    for group in docs.values():
        holder = only(r["holder"] for r in group)
        date = only(f"{r['year']}|{r['days']}" for r in group if r["year"])
        for r in group:
            if not r["holder"]:
                r["holder"] = holder or "doc:" + r["document"]
                r["holder_rule"] = "mesmo_documento" if holder else "nao_identificado"
            if not r["year"]:
                if date:
                    r["year"], r["days"] = date.split("|")
                r["date_rule"] = "mesmo_documento" if date else "sem_data"
            if not r["year"] and covers and r["document"] in covers:
                r["year"], r["days"] = covers[r["document"]]
                if r["year"]:
                    r["date_rule"] = "rotulo_no_pdf"
    names = defaultdict(Counter)
    for r in rows:
        if r["name_raw"]:
            names[r["holder"]][r["name_raw"]] += 1
    for r in rows:
        best = sorted(names[r["holder"]].items(), key=lambda x: (-x[1], x[0]))
        r["name"] = best[0][0] if best else "Não identificado"
        out = {"jurisdiction_review": "fora do Brasil ou a confirmar", "blank": "bloco em branco"}
        r["excluded"] = out.get(r["previous"], "")
    return rows


def units_of(rows):
    groups = defaultdict(list)
    for r in rows:
        if r["excluded"]:
            continue
        when = r["days"] if r["year"] else r["document"]
        key = (r["holder"], r["version"], r["year"], when)
        groups[hashlib.sha256(repr(key).encode()).hexdigest()].append(r)
    return dict(sorted(groups.items()))


@lru_cache(maxsize=None)
def pdf_pages(path):
    try:
        import fitz

        with fitz.open(path) as doc:
            return tuple(p.get_text() for p in doc)
    except ImportError:
        if not shutil.which("pdftotext"):
            raise SystemExit("Instale PyMuPDF ou pdftotext para conferir as páginas")
        out = subprocess.run(
            ["pdftotext", "-raw", "-enc", "UTF-8", str(path), "-"], capture_output=True, check=True
        ).stdout.decode("utf8", "replace")
        return tuple(out.split("\f")[:-1])


def table_findings(edition):
    """Registros de NC extraídos das tabelas de produção, por bloco."""
    history = edition / "nc_history"
    events = {x["event_id"]: x for x in read(history / "events.csv")}
    ids = {x["source_id"]: x["event_id"] for x in read(history / "event_sources.csv")}
    found = defaultdict(list)
    for s in read(history / "sources.csv"):
        if s["source"] == "table" and s["scope_hint"] == "production" and s["block_hint"]:
            found[s["block_hint"]].append(
                dict(
                    event=ids[s["source_id"]],
                    year=events[ids[s["source_id"]]]["year_hint"],
                    page=int(s["page"]),
                    wording=re.sub(r"\W", "", plain(s["finding"])),
                    finding=norm(s["finding"]),
                    criteria={i.rsplit(".", 1)[0] for i in s["indicators"].split()},
                    pdf=s["pdf"],
                )
            )
    return found


def classify(units, texts, hints, pages, tables):
    matrix = []
    for unit, blocks in units.items():
        year = blocks[0]["year"]
        for k in codes:
            src = [texts[r["block_id"], k] for r in blocks]
            status, control = reconcile(src)
            votes = Counter()
            for x in src:
                votes.update(hints[x["block_id"], k])
            status, reason, refs = judge(k, status, control, src, pages, votes)
            if status == "SE":
                verified = [
                    e
                    for r in blocks
                    for e in tables.get(r["block_id"], ())
                    if k in e["criteria"]
                    and e["year"] == year != ""
                    and len(e["finding"]) >= 25
                    and e["finding"] in norm(texts[r["block_id"], k]["findings"])
                    and compact(e["finding"]) in pages[r["document"]][e["page"] - 1]
                ]
                findings = "".join(x["findings"] for x in src)
                if verified and reason.startswith("registro"):
                    status, reason = "NC", "NC de tabela associada à auditoria"
                elif (
                    not findings
                    and "?" not in " | ".join(refs)
                    and all(specific(k, x["passage"]) for x in src)
                    and reason != "divergência entre fontes"
                ):
                    status, reason = "C", specific(k, src[0]["passage"])
            matrix.append(
                dict(
                    unit=unit,
                    criterion=k,
                    status=status,
                    reason=reason,
                    sources=" | ".join(refs),
                    passage="\n".join(dict.fromkeys(x["passage"] for x in src)),
                )
            )
    return matrix


def repeats(units, matrix, tables):
    """Mesma auditoria republicada: texto, classes, ano, versão e registros iguais."""
    cells = defaultdict(list)
    for x in matrix:
        cells[x["unit"]].append((x["criterion"], x["passage"], x["status"]))
    seen, duplicate = defaultdict(list), {}
    wordings = {
        u: {e["wording"] for r in b for e in tables.get(r["block_id"], ())}
        for u, b in units.items()
    }
    for u, blocks in units.items():
        if not any(p for _, p, _ in cells[u]):
            continue
        originals = seen[blocks[0]["year"], blocks[0]["version"], tuple(cells[u])]
        for other in originals:
            if same_registers(wordings[u], wordings[other]):
                duplicate[u] = other
                break
        else:
            originals.append(u)
    return duplicate


def counted(matrix, keep):
    return Counter(x["status"] for x in matrix if x["unit"] in keep)


def build(edition, originals):
    edition = Path(edition)
    review = edition / "full_review"
    profiles = {x["block_id"]: x for x in read(edition / "profiles.csv")}
    mapping = read(review / "unit_map.csv")
    need = {m["block_id"].split("#")[0] for m in mapping}
    paths = locate(Path(originals), need)
    if set(paths) != need:
        raise SystemExit(f"PDFs ausentes ou alterados: {len(need - set(paths))}")
    originals_text = {u: pdf_pages(p) for u, p in paths.items()}
    covers = {u: cover_date(t) for u, t in originals_text.items()}
    spans = {r["block_id"]: (int(r["start"]), int(r["end"])) for r in read(review / "versions.csv")}
    documents = {u: norm(" ".join(t)) for u, t in originals_text.items()}
    rows = identify(mapping, profiles, covers, sections(spans, originals_text), documents)
    units = units_of(rows)
    texts = {(x["block_id"], x["criterion_id"]): x for x in read(review / "semantic.csv")}
    hints = defaultdict(Counter)
    for x in read(review / "component_review.csv"):
        hints[x["block_id"], x["criterion"]][x["route"]] += 1
    pages = {u: [compact(t) for t in originals_text[u]] for u in paths}
    tables = table_findings(edition)
    matrix = classify(units, texts, hints, pages, tables)
    duplicate = repeats(units, matrix, tables)

    audits = []
    for u, blocks in units.items():
        first = blocks[0]
        audits.append(
            dict(
                unit=u,
                name=first["name"],
                holder=first["holder"],
                year=first["year"] or "sem data",
                version=first["version"],
                tier="comparável" if first["version"] in SCREEN else "versão sem catálogo",
                blocks=len(blocks),
                documents=len({r["document"] for r in blocks}),
                pdfs=" | ".join(sorted({r["pdf"] for r in blocks})),
                **metrics(counted(matrix, {u})),
                duplicate_of=duplicate.get(u, ""),
            )
        )
    unique = [a for a in audits if not a["duplicate_of"]]
    keep = {a["unit"] for a in unique}

    def totals(subset):
        ids = {a["unit"] for a in subset}
        return dict(audits=len(subset), **metrics(counted(matrix, ids)))

    used = {r["document"] for r in rows if not r["excluded"]}
    inventory = read(review / "documents.csv")
    summary = dict(
        documents=len(inventory),
        documents_analysed=len(used),
        documents_without_block=sum(x["scope"] != "com_bloco" for x in inventory),
        documents_excluded=len({r["document"] for r in rows} - used),
        blocks=len(rows),
        blocks_analysed=sum(not r["excluded"] for r in rows),
        blocks_excluded=dict(Counter(r["excluded"] for r in rows if r["excluded"])),
        audits=len(audits),
        audits_unique=len(unique),
        audits_unidentified=sum(a["name"] == "Não identificado" for a in unique),
        audits_without_date=sum(a["year"] == "sem data" for a in unique),
        holders=len({a["holder"] for a in unique if not a["holder"].startswith("doc:")}),
        total=totals(unique),
        by_tier={t: totals([a for a in unique if a["tier"] == t]) for t in sorted({a["tier"] for a in unique})},
        rules=dict(Counter(r["holder_rule"] for r in rows if not r["excluded"])),
        date_rules=dict(Counter(r["date_rule"] for r in rows if not r["excluded"])),
    )
    by_year = [
        dict(year=y, tier=t, **totals([a for a in unique if (a["year"], a["tier"]) == (y, t)]))
        for y, t in sorted({(a["year"], a["tier"]) for a in unique})
    ]
    criteria = []
    for k in codes:
        for t in sorted({a["tier"] for a in unique}):
            ids = {a["unit"] for a in unique if a["tier"] == t}
            count = Counter(x["status"] for x in matrix if x["criterion"] == k and x["unit"] in ids)
            criteria.append(dict(criterion=k, tier=t, **metrics(count)))

    areas = by_holder_year(
        [r for r in rows if not r["excluded"]],
        {r["pdf"]: pdf_pages(paths[r["document"]]) for r in rows if not r["excluded"]},
    )

    stamp = hashlib.sha256(
        Path(__file__).read_bytes().replace(b"\r\n", b"\n")
        + json.dumps([rows, matrix, areas], sort_keys=True).encode()
    ).hexdigest()[:16]
    out = edition / "corpus" / stamp
    out.mkdir(parents=True, exist_ok=True)
    names = [("identity", rows), ("audits", audits), ("matrix", matrix), ("by_year", by_year), ("criteria", criteria), ("areas", areas)]
    for name, items in names:
        write(out / (name + ".csv"), items, list(items[0]))
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf8")
    (out / "ACERVO.md").write_text(report(summary), encoding="utf8")
    (out.parent / "LATEST").write_text(stamp, encoding="utf8")
    return out


def report(s):
    line = "| {} | {audits} | {C} | {NC} | {SE} | {NA} | {coverage_pct}% |"
    out = [
        "# Acervo inteiro",
        "",
        f"{s['documents']} documentos distintos, {s['documents_analysed']} analisados. "
        f"{s['audits_unique']} auditorias sem repetição (de {s['audits']}); "
        f"{s['audits_unidentified']} sem nome identificado e {s['audits_without_date']} sem data.",
        "",
        "| Recorte | Auditorias | C | NC | SE | NA | Cobertura |",
        "|---|---|---|---|---|---|---|",
        line.format("Todas", **s["total"]),
        *(line.format(t, **v) for t, v in s["by_tier"].items()),
        "",
        "Em versões sem catálogo, C não passa pela exigência de componente direto e fica como SE:",
        "compare C e cobertura só dentro do recorte comparável.",
        "Identidade resolvida por regra, não por leitura humana. Precisão não medida.",
    ]
    return "\n".join(out) + "\n"
