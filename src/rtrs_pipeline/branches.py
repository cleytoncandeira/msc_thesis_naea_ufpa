"""Análise das filiais que têm imóvel do CAR: o que o satélite registra antes e durante a certificação.

A unidade é o imóvel (código do CAR), para a mesma fazenda escrita de duas formas não contar duas vezes.
"""

from collections import defaultdict
from html import escape

YEARS = range(2017, 2026)
PHASES = ("antes", "durante", "depois")
TOLERANCE = 0.25
MIN_HA = 6.25


def area_check(candidates, mapped):
    """Compara a área do CAR com os números escritos na linha da filial no relatório."""
    if not candidates:
        return "sem_area_lida"
    if any(abs(mapped - a) <= TOLERANCE * a for a in candidates):
        return "confere"
    if mapped < min(candidates):
        return "car_menor"
    if mapped > max(candidates):
        return "car_maior"
    return "nao_confere"


def phase(year, first, last):
    return "antes" if year < first else "depois" if year > last else "durante"


def properties(rows, parcels):
    """code -> imóvel, com os anos auditados e os nomes sob os quais apareceu."""
    out = {}
    for r in rows:
        p = parcels.get(r["car"])
        if not p:
            continue
        x = out.setdefault(
            r["car"],
            dict(code=r["car"], parcel=p, years=set(), names=set(), groups=set(), checks=set()),
        )
        x["years"].add(int(r["year"]))
        x["names"].add(r["farm"])
        x["groups"].add(r["group"])
        x["checks"].add(r["area_check"])
    for x in out.values():
        # basta uma tabela com área compatível; sem isso vale a divergência encontrada
        order = ("confere", "car_menor", "car_maior", "nao_confere", "sem_area_lida")
        x["area"] = next(c for c in order if c in x["checks"])
        x["first"], x["last"] = min(x["years"]), max(x["years"])
    return out


def rates(items, evidence):
    """Por fase: imóveis-ano, área somada, total observado e imóveis-ano com sinal."""
    out = {f: dict(years=0, ha=0.0, total=0.0, hit=0) for f in PHASES}
    for x in items:
        series = x["parcel"][evidence]
        if series is None:
            continue
        for y in YEARS:
            cell = out[phase(y, x["first"], x["last"])]
            value = series.get(y, series.get(str(y), 0))
            cell["years"] += 1
            cell["ha"] += x["parcel"]["mapped_ha"]
            cell["total"] += value
            cell["hit"] += value > 0
    for cell in out.values():
        # por mil hectares de imóvel e por ano
        cell["rate"] = 1000 * cell["total"] / cell["ha"] if cell["ha"] else 0.0
        cell["share"] = 100 * cell["hit"] / cell["years"] if cell["years"] else 0.0
    return out


def crossing(rows, parcels):
    """(critério, veredito, há sinal) -> imóveis-ano distintos de cada grupo."""
    seen, out = set(), defaultdict(int)
    for r in rows:
        if r["car"] not in parcels:
            continue
        for criterion in ("4.4", "4.2"):
            label = criterion.replace(".", "_")
            value = r[f"satellite_{label}"]
            key = (criterion, r["certificate"], r["car"], r["year"])
            if value == "" or key in seen:
                continue
            seen.add(key)
            out[criterion, r[f"verdict_{label}"] or "nao_declara", value >= (MIN_HA if criterion == "4.4" else 1)] += 1
    return out


def total(x, evidence, when=None):
    series = x["parcel"][evidence] or {}
    return sum(
        v for y, v in series.items() if int(y) in YEARS and (when is None or phase(int(y), x["first"], x["last"]) == when)
    )


def analyse(rows, parcels):
    items = properties(rows, parcels)
    measured = [x for x in items.values() if x["parcel"]["prodes"] is not None]
    checked = [x for x in measured if x["area"] == "confere"]
    groups = defaultdict(list)
    for x in items.values():
        for g in x["groups"]:
            groups[g].append(x)
    return dict(
        rows=len(rows),
        located=sum(bool(r["coordinates"]) for r in rows),
        matched=sum(bool(r["car"]) for r in rows),
        items=items,
        measured=len(measured),
        checks={c: sum(x["area"] == c for x in items.values()) for c in
                ("confere", "car_menor", "car_maior", "nao_confere", "sem_area_lida")},
        sets={
            "Todos os imóveis": measured,
            "Só área compatível": checked,
        },
        crossing=crossing(rows, parcels),
        groups=groups,
    )


def table(result):
    """Uma linha por imóvel, para o CSV."""
    out = []
    for x in result["items"].values():
        p = x["parcel"]
        row = dict(
            car=x["code"],
            grupos=" | ".join(sorted(x["groups"])),
            fazendas=" | ".join(sorted(x["names"])),
            anos_auditados=" ".join(map(str, sorted(x["years"]))),
            area_car_ha=p["mapped_ha"],
            area_confere=x["area"],
            situacao_car=p["status"],
            car_criado=p["created"],
        )
        for when in PHASES:
            row[f"ha_desmatados_{when}"] = "" if p["prodes"] is None else round(total(x, "prodes", when), 1)
            row[f"focos_{when}"] = total(x, "fires", when)
        out.append(row)
    return sorted(out, key=lambda r: -(r["ha_desmatados_durante"] or 0))


def br(value, digits=0):
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def bars(result, evidence, key, unit, digits):
    """Barras agrupadas: uma dupla por fase (todos x só área compatível)."""
    data = {name: rates(items, evidence) for name, items in result["sets"].items()}
    top = max((c[key] for d in data.values() for c in d.values()), default=0) or 1
    out = [f'<svg viewBox="0 0 640 260" role="img" aria-label="{escape(unit)}">']
    for i, when in enumerate(PHASES):
        for j, (name, d) in enumerate(data.items()):
            c = d[when]
            h = 180 * c[key] / top
            x = 70 + i * 190 + j * 62
            out.append(
                f'<g><title>{name}, {when}: {br(c[key], digits)} {unit} ({br(c["years"])} imóveis-ano)</title>'
                f'<rect x="{x}" y="{210 - h:.1f}" width="58" height="{h:.1f}" rx="3" class="s{j}"/>'
                f'<text class="v" x="{x + 29}" y="{204 - h:.1f}">{br(c[key], digits)}</text></g>'
            )
        out.append(f'<text x="{130 + i * 190}" y="232">{when} da certificação</text>')
        out.append(f'<text class="n" x="{130 + i * 190}" y="250">{br(data["Todos os imóveis"][when]["years"])} imóveis-ano</text>')
    out.append('<line x1="40" x2="620" y1="210" y2="210"/></svg>')
    return "".join(out)


def html(headers, rows):
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in r) + "</tr>" for r in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


VERDICTS = (
    ("nega", "Declara que não houve"),
    ("afirma", "Só afirma conformidade ou proibição"),
    ("reconhece", "Reconhece ou registra não conformidade"),
    ("nao_declara", "Não diz"),
)


def cross_table(result, criterion):
    rows = []
    for code, label in VERDICTS:
        yes, no = result["crossing"][criterion, code, True], result["crossing"][criterion, code, False]
        if yes + no:
            rows.append((label, br(yes), br(no), f"{br(100 * yes / (yes + no))}%"))
    return html(("O que o relatório da matriz diz", "Com sinal", "Sem sinal", "% com sinal"), rows)


def group_table(result):
    rows = []
    for name, items in result["groups"].items():
        cleared = sum(total(x, "prodes", "durante") for x in items)
        rows.append(
            (
                name,
                len(items),
                sum(x["area"] == "confere" for x in items),
                sum(total(x, "prodes", "durante") >= MIN_HA for x in items),
                cleared,
                sum(total(x, "fires", "durante") > 0 for x in items),
            )
        )
    rows.sort(key=lambda r: (-r[4], r[0]))
    return html(
        ("Grupo", "Imóveis", "Área compatível", "Com desmatamento", "ha durante", "Com focos"),
        [(a, b, c, d, br(e), f) for a, b, c, d, e, f in rows],
    )


def top_table(result):
    labels = dict(confere="compatível", car_menor="CAR menor", car_maior="CAR maior",
                  nao_confere="não bate", sem_area_lida="não lida")
    items = sorted(result["items"].values(), key=lambda x: -total(x, "prodes", "durante"))[:20]
    return html(
        ("Fazenda", "Grupo", "Anos auditados", "Área do CAR (ha)", "Área x relatório", "ha durante", "CAR"),
        [
            (
                " / ".join(sorted(x["names"])),
                " / ".join(sorted(x["groups"])),
                f"{x['first']}–{x['last']}",
                br(x["parcel"]["mapped_ha"]),
                labels[x["area"]],
                br(total(x, "prodes", "durante"), 1),
                x["code"],
            )
            for x in items
            if total(x, "prodes", "durante") > 0
        ],
    )


STYLE = """
:root{--bg:#f6f5f1;--card:#fff;--ink:#15211e;--ink2:#54605c;--line:#e0dfd8;--brand:#0e4f45;--s0:#2a78d6;--s1:#eb6834}
@media(prefers-color-scheme:dark){:root{--bg:#121513;--card:#1b1d1c;--ink:#f1f2ee;--ink2:#a9b0ac;--line:#33352f;--brand:#0b3b34;--s0:#3987e5;--s1:#d95926}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,"Segoe UI",sans-serif}
header{background:var(--brand);color:#fff;padding:20px 24px}h1{margin:0;font-size:22px}
main{max-width:1100px;margin:0 auto;padding:16px 20px 60px}h2{font-size:17px;margin:28px 0 8px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;min-width:0}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}.stats b{display:block;font-size:26px}
svg{width:100%;height:auto}text{fill:var(--ink2);font-size:13px;text-anchor:middle}text.v{fill:var(--ink)}text.n{font-size:11px}
line{stroke:var(--line)}.s0{fill:var(--s0)}.s1{fill:var(--s1)}
i{display:inline-block;width:11px;height:11px;border-radius:3px;margin:0 6px 0 14px}
.scroll{overflow:auto;max-height:480px}table{border-collapse:collapse;width:100%;font-size:13px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}th{position:sticky;top:0;background:var(--card)}
.muted{color:var(--ink2);font-size:13px}
"""


def page(result):
    checks = result["checks"]
    stats = (
        (result["rows"], "linhas filial × auditoria"),
        (result["matched"], "linhas com imóvel do CAR"),
        (len(result["items"]), "imóveis distintos"),
        (checks["confere"], "com área compatível com o relatório"),
    )
    legend = '<p><i style="background:var(--s0)"></i>Todos os imóveis<i style="background:var(--s1)"></i>Só área compatível</p>'
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Filiais com CAR</title><style>{STYLE}</style></head><body>
<header><h1>Filiais com imóvel do CAR: o que o satélite registra</h1><div>Uso local: contém nomes de fazendas e grupos.</div></header><main>
<div class="stats">{"".join(f'<div class="card"><b>{br(v)}</b>{t}</div>' for v, t in stats)}</div>
<p class="muted">Área do CAR contra a do relatório: {br(checks["confere"])} compatíveis (±25%), {br(checks["car_menor"])} com CAR menor,
{br(checks["car_maior"])} com CAR maior, {br(checks["nao_confere"])} sem correspondência e {br(checks["sem_area_lida"])} sem área lida.</p>
<h2>Desmatamento antes, durante e depois da certificação</h2>{legend}
<div class="two"><div class="card"><b>Hectares por mil hectares de imóvel, por ano</b>{bars(result, "prodes", "rate", "ha por mil ha/ano", 2)}</div>
<div class="card"><b>% dos imóveis-ano com algum desmatamento</b>{bars(result, "prodes", "share", "%", 1)}</div></div>
<h2>Fogo antes, durante e depois da certificação</h2>{legend}
<div class="two"><div class="card"><b>Focos de calor por mil hectares de imóvel, por ano</b>{bars(result, "fires", "rate", "focos por mil ha/ano", 2)}</div>
<div class="card"><b>% dos imóveis-ano com algum foco</b>{bars(result, "fires", "share", "%", 1)}</div></div>
<h2>O que o relatório diz x o que o satélite mostra (imóvel × ano de auditoria)</h2>
<div class="two"><div class="card"><b>4.4 · desmatamento acumulado desde 2017</b>{cross_table(result, "4.4")}</div>
<div class="card"><b>4.2 · fogo no ano e no anterior</b>{cross_table(result, "4.2")}</div></div>
<h2>Por grupo (anos entre a primeira e a última auditoria)</h2><div class="card">{group_table(result)}</div>
<h2>Os 20 imóveis com mais desmatamento durante a certificação</h2><div class="card">{top_table(result)}</div>
<h2>Como ler</h2><div class="card"><ul>
<li>“Durante” vai da primeira à última auditoria lida em que o imóvel aparece; a certificação real pode ter começado antes ou seguido depois.</li>
<li>O desmatamento é do PRODES/INPE de 2017 a 2025; por isso “antes” cobre poucos anos para quem se certificou cedo. As fases comparam anos diferentes, e a tendência regional não está descontada.</li>
<li>Sinal no satélite não prova infração: a supressão pode ter sido autorizada, e o foco pode não ser queima do produtor.</li>
<li>O CAR é o cadastro de hoje. O nome, a posição e a área de cada filial foram lidos por programa: confira no PDF antes de citar.</li>
</ul></div></main></body></html>"""
