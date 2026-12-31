"""Fechamento do estudo: funis, resultados cruzados, amostras para validação humana e concordância.

Tudo sai das mesmas linhas do painel, para os números do texto poderem ser conferidos num CSV.
"""

import csv
import hashlib
from collections import Counter, defaultdict
from itertools import combinations

from . import car, declarations

THEMES = {"4.4": "desmatamento", "4.2": "fogo"}
CLASSES = {"4.4": declarations.CONVERSION, "4.2": declarations.FIRE}
STANCE_LABELS = dict(
    nega="Declara que não houve",
    afirma="Só afirma conformidade ou proibição",
    reconhece="Reconhece ou registra não conformidade",
    nao_declara="Não diz",
)
EVIDENCE = ("sinal", "sem_sinal", "sem_imovel", "sem_coordenada")
PER_LABEL, PER_THEME, FARMS = 8, 60, 50
VERIFIABILITY = dict(
    imagens_ou_mapas="Cita imagens ou mapas",
    datas_das_imagens="Informa o ano das imagens",
    sensor="Nomeia o satélite",
    mapa_rtrs="Cita o mapa de áreas prioritárias da RTRS",
    car="Cita o CAR",
    fonte_oficial="Cita fonte pública (PRODES, MapBiomas, IBAMA, INPE)",
    campo="Cita visita de campo",
    entrevista="Cita entrevista",
    autorizacao="Cita autorização de supressão",
    estudo_de_carbono="Cita estudo de carbono",
)


def _order(*parts):
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()


def funnel(summary, declared, audit_rows, units):
    """Cada etapa parte da anterior do mesmo nível; `saiu` é o que ficou pelo caminho."""
    out = []

    def add(level, step, n, reason="", base=None):
        out.append(dict(nivel=level, etapa=step, n=n, saiu="" if base is None else base - n, motivo=reason))
        return n

    n = add("relatório", "documentos distintos no acervo", summary["documents"])
    add("relatório", "documentos analisados", summary["documents_analysed"], "sem bloco de auditoria, fora do Brasil ou em branco", n)
    n = add("auditoria", "auditorias reconstituídas", summary["audits"])
    n = add("auditoria", "sem repetição", summary["audits_unique"], "mesma auditoria publicada em mais de um documento", n)
    n = add("auditoria", "versão do padrão com catálogo", summary["by_tier"]["comparável"]["audits"], "versão sem catálogo de critérios", n)
    dated = len({r["unit"] for r in declared})
    add("auditoria", "com ano identificado", dated, "relatório sem data legível", n)
    for criterion, theme in THEMES.items():
        rows = [r for r in audit_rows if r["criterion"] == criterion]
        located = add(f"auditoria · {theme}", "com coordenada (própria ou do mesmo certificado)", len(rows), "nenhuma coordenada no certificado", dated)
        add(f"auditoria · {theme}", "com imóvel do CAR e satélite", sum(r["evidence"] != "sem_imovel" for r in rows), "sem imóvel do CAR no ponto", located)
    n = add("filial", "linhas filial × auditoria", len(units))
    listed = len({u["unit"] for u in units})
    add("filial", "auditorias com ao menos uma filial identificada", listed, "relatório sem lista de unidades legível", dated)
    add("filial", "com nome lido", sum(not u["farm"].startswith("Sem nome") for u in units), "só a posição foi lida", n)
    located = add("filial", "com coordenada (própria ou de outra auditoria)", sum(bool(u["coordinates"]) for u in units), "o relatório não informa a posição", n)
    matched = add("filial", "com imóvel do CAR", sum(bool(u["car"]) for u in units), "sem imóvel do CAR no ponto", located)
    add("filial", "com PRODES medido", sum(u["satellite_4_4"] != "" for u in units), "imóvel fora da área de PRODES carregada", matched)
    codes = {u["car"] for u in units if u["car"]}
    n = add("imóvel", "imóveis do CAR distintos", len(codes))
    add("imóvel", "com área compatível com o relatório", len({u["car"] for u in units if u["area_check"] == "confere"}), "área diferente ou não lida", n)
    return out


def _count(rows):
    """rows: (classe, evidência) -> linhas da tabela de resultados."""
    table = defaultdict(Counter)
    for label, evidence in rows:
        table[label][evidence] += 1
    for label in STANCE_LABELS:
        c = table.get(label)
        if not c:
            continue
        compared = c["sinal"] + c["sem_sinal"]
        yield dict(
            relatorio=STANCE_LABELS[label],
            total=sum(c.values()),
            **{e: c[e] for e in EVIDENCE},
            pct_com_sinal=round(100 * c["sinal"] / compared, 1) if compared else "",
        )


def results(declared, audit_rows, units, parcels=()):
    """O que o relatório declara x o satélite, em várias unidades de análise."""
    parcels = dict(parcels)
    out = []
    for criterion, theme in THEMES.items():
        label = criterion.replace(".", "_")
        rule = car.RULES[criterion]
        found = {r["unit"]: r["evidence"] for r in audit_rows if r["criterion"] == criterion}
        levels = {
            "auditoria": [(r["stance"], found.get(r["unit"], "sem_coordenada")) for r in declared if r["criterion"] == criterion]
        }
        farms, properties, checked, active, distinct = [], {}, {}, {}, {}
        for u in units:
            value = u[f"satellite_{label}"]
            evidence = (
                "sem_coordenada" if not u["coordinates"]
                else "sem_imovel" if value == ""
                else "sinal" if value >= rule["min"] else "sem_sinal"
            )
            stance = u[f"verdict_{label}"] or "nao_declara"
            farms.append((stance, evidence))
            if value != "":
                key = (u["certificate"], u["car"], u["year"])
                properties.setdefault(key, (stance, evidence))
                if u["area_check"] == "confere":
                    checked.setdefault(key, (stance, evidence))
                    if parcels.get(u["car"], {}).get("status") == "AT":
                        active.setdefault(key, (stance, evidence))
                # um imóvel conta uma vez em cada classe, com sinal se teve em algum ano auditado
                if distinct.get((stance, u["car"])) != "sinal":
                    distinct[stance, u["car"]] = evidence
        levels["filial"] = farms
        levels["imóvel × ano"] = list(properties.values())
        levels["imóvel × ano, área compatível"] = list(checked.values())
        levels["imóvel × ano, área compatível e cadastro ativo"] = list(active.values())
        levels["imóvel distinto"] = [(stance, evidence) for (stance, _), evidence in distinct.items()]
        for level, rows in levels.items():
            out += [dict(tema=theme, unidade=level, **x) for x in _count(rows)]
    return out


def verifiability(declared):
    """O que o texto oferece para alguém refazer a verificação."""
    out = []
    for criterion, theme in THEMES.items():
        rows = [r for r in declared if r["criterion"] == criterion]

        def add(group, item, n):
            out.append(dict(tema=theme, grupo=group, item=item, auditorias=n, de=len(rows), pct=round(100 * n / len(rows), 1) if rows else ""))

        for code, name in CLASSES[criterion].items():
            add("o que o texto diz", name, sum(r["label"] == code for r in rows))
        if criterion == "4.4":
            for code, name in VERIFIABILITY.items():
                add("prova citada", name, sum(bool(r["method"].get(code)) for r in rows))
        else:
            for code, name in (("campo", "observação em campo"), ("relato", "entrevista ou relato"), ("satelite", "satélite ou focos de calor"), ("norma_ou_placa", "norma ou placa de proibição")):
                add("base da negativa", name, sum(r["label"] == "nega" and code in r["detail"].split(" + ") for r in rows))
            add("base da negativa", "nenhuma base dita", sum(r["label"] == "nega" and not r["detail"] for r in rows))
        add("texto repetido", "trecho idêntico ao de outra auditoria", sum(r["repeated_in"] > 0 for r in rows))
    return out


def text_sample(declared):
    """Trechos distintos por tema: até PER_LABEL de cada classe e o restante por sorteio fixo."""
    out = []
    for criterion, theme in THEMES.items():
        distinct = {}
        for r in declared:
            if r["criterion"] == criterion:
                distinct.setdefault(r["text_key"], r)
        order = sorted(distinct.values(), key=lambda r: _order("trecho", criterion, r["text_key"]))
        taken, per = [], Counter()
        for r in order:
            if per[r["label"]] < PER_LABEL:
                per[r["label"]] += 1
                taken.append(r)
        taken += [r for r in order if r not in taken][: max(0, PER_THEME - len(taken))]
        out += [
            dict(id=f"{theme[:3].upper()}-{r['text_key'][:8]}", tema=theme, ano=r["year"], relatorio=r["sources"], texto=r["text"], classe=r["label"])
            for r in taken
        ]
    return sorted(out, key=lambda r: (r["tema"], _order("ordem", r["id"])))


def farm_sample(units, parcels):
    first = {}
    for u in units:
        if u["car"] in parcels:
            first.setdefault(u["car"], u)
    chosen = sorted(first, key=lambda code: _order("imovel", code))[:FARMS]
    return [
        dict(
            id=f"CAR-{_order('imovel', code)[:8]}",
            fazenda=first[code]["farm"],
            ano=first[code]["year"],
            relatorio=first[code]["report"],
            coordenada=first[code]["coordinates"],
            car=code,
            area_car_ha=parcels[code]["mapped_ha"],
            confere="",
            observacao="",
        )
        for code in chosen
    ]


def kappa(a, b):
    """Kappa de Cohen entre duas listas de classes na mesma ordem."""
    n = len(a)
    if not n:
        return None
    observed = sum(x == y for x, y in zip(a, b)) / n
    left, right = Counter(a), Counter(b)
    expected = sum(left[k] * right[k] for k in left) / n**2
    return None if expected == 1 else (observed - expected) / (1 - expected)


def agreement(sample, readers):
    """readers: nome -> {id: classe}. Compara cada par, incluindo o programa, por tema."""
    everyone = dict(readers, programa={r["id"]: r["classe"] for r in sample})
    out = []
    for criterion, theme in THEMES.items():
        ids = [r["id"] for r in sample if r["tema"] == theme]
        for left, right in combinations(everyone, 2):
            both = [i for i in ids if everyone[left].get(i) and everyone[right].get(i)]
            if not both:
                continue
            a, b = [everyone[left][i] for i in both], [everyone[right][i] for i in both]
            k = kappa(a, b)
            out.append(
                dict(
                    tema=theme,
                    par=f"{left} x {right}",
                    trechos=len(both),
                    concordancia_pct=round(100 * sum(x == y for x, y in zip(a, b)) / len(both), 1),
                    kappa="" if k is None else round(k, 3),
                )
            )
    return out


def read_filled(folder):
    """Planilhas preenchidas pelas pessoas: leitor_<nome>.csv com as colunas id e classe."""
    out = {}
    if folder.is_dir():
        for path in sorted(folder.glob("leitor_*.csv")):
            with path.open(encoding="utf-8-sig", newline="") as f:
                sample = f.read(2048)
                f.seek(0)
                rows = csv.DictReader(f, delimiter=";" if sample.count(";") > sample.count(",") else ",")
                marks = {r["id"]: r["classe"].strip().lower() for r in rows if r.get("classe", "").strip()}
            if marks:
                out[path.stem.removeprefix("leitor_")] = marks
    return out


def guide():
    lines = [
        "VALIDAÇÃO HUMANA DA LEITURA DOS RELATÓRIOS",
        "",
        "Duas pessoas, cada uma sem ver a outra e sem abrir validacao_gabarito.csv.",
        "1. Copie validacao_trechos.csv para outputs/observatorio/validacao/leitor_SEUNOME.csv.",
        "2. Na coluna classe escreva um dos códigos abaixo, conforme o tema. Na dúvida, abra a página do PDF.",
        "3. Gere o painel de novo: a concordância sai em concordancia.csv (percentual e Kappa de Cohen).",
        "",
    ]
    for criterion, theme in THEMES.items():
        lines.append(theme.upper())
        lines += [f"  {code:<18}{name}" for code, name in CLASSES[criterion].items()]
        lines.append("")
    lines += [
        "validacao_imoveis.csv: abra o relatório na página indicada e responda em confere se o imóvel do CAR",
        "é a fazenda da linha (sim, nao ou duvida).",
    ]
    return "\n".join(lines) + "\n"


def write(folder, name, rows, fields=None):
    if not rows:
        return
    with (folder / name).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields or list(rows[0]), extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def report(out, summary, declared, audit_rows, units, parcels, filled):
    """Grava as tabelas do estudo na pasta do painel."""
    write(out, "estudo_funil.csv", funnel(summary, declared, audit_rows, units))
    write(out, "estudo_resultados.csv", results(declared, audit_rows, units, parcels))
    write(out, "estudo_verificabilidade.csv", verifiability(declared))
    write(out, "declaracoes.csv", declared, [
        "unit", "name", "year", "version", "criterion", "label", "stance", "detail", "sentence",
        "matrix_status", "repeated_in", "completed", "sources", "text",
    ])
    sample = text_sample(declared)
    write(out, "validacao_trechos.csv", [dict(r, classe="") for r in sample])
    write(out, "validacao_gabarito.csv", sample, ["id", "tema", "classe"])
    write(out, "validacao_imoveis.csv", farm_sample(units, parcels))
    write(out, "concordancia.csv", agreement(sample, read_filled(filled)) if read_filled(filled) else [])
    (out / "validacao_instrucoes.txt").write_text(guide(), encoding="utf-8")
