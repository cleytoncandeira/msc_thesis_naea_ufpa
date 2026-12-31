"""Resultados consolidados e verificados a partir da síntese publicada.

Somente biblioteca padrão. Não altera classificações: recalcula indicadores,
separa cobertura documental de desempenho e registra o que não foi medido.
"""

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from .domain import codes
from .integrity import digest, inputs, latest, require, second_read
from .storage import read, write

STATES = ("C", "NC", "SE", "NA")
GROUPS = Path(__file__).with_name("reference") / "organization_groups.csv"
# Diagnóstico para revisão humana. Nunca promove SE a C.
FAVORABLE = re.compile(
    r"\bnao (?:ha|houve|foi|foram|existe|existem)\b[^.]{0,80}"
    r"(?:trabalho (?:forcado|infantil|escravo)|criancas?|trabalhadores menores|menores de|discriminac|"
    r"queimad|indicios?|reclamac|disputa|conflito|conversao|abertura)"
)


def text_digest(path):
    """Hash de arquivo do repositório, igual em checkouts CRLF e LF."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def plain(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def group_of(name, rules):
    for r in rules:
        if re.search(r["pattern"], plain(name)):
            return r["group"]
    return name.strip() or "sem nome"


def pct(part, whole):
    return round(100 * part / whole, 2) if whole else None


def metrics(count):
    c, n, s = count["C"], count["NC"], count["SE"]
    return dict(
        C=c,
        NC=n,
        SE=s,
        NA=count["NA"],
        coverage_pct=pct(c + n, c + n + s),
        observed_balance=pct(c - n, c + n),
    )


def sensitivity(count, scenario):
    c, n, s = count["C"], count["NC"], count["SE"]
    rows = [
        ("SE fora do escore (principal)", c - n, c + n),
        ("SE vale 0", c - n, c + n + s),
        ("SE vale -1 (convenção anterior)", c - n - s, c + n + s),
    ]
    return [dict(scenario=scenario, rule=r, score=pct(a, b)) for r, a, b in rows]


def load(edition):
    review = edition / "full_review"
    synthesis, manifest = latest(review / "synthesis")
    declared = inputs(manifest)
    for name in ("matrix.csv", "blind.csv"):
        require(digest(synthesis / name) == manifest["files"][name], name + " alterado")
    for name in ("units", "event_links", "action_history"):
        key = f"full_review/{name}.csv"
        require(digest(edition / key) == declared[key], name + " divergente")
    return dict(
        synthesis=synthesis.name,
        matrix=read(synthesis / "matrix.csv"),
        blind=read(synthesis / "blind.csv"),
        second=read(second_read(edition, synthesis, manifest)),
        units=read(review / "units.csv"),
        links=read(review / "event_links.csv"),
        history=read(review / "action_history.csv"),
    )


def check_matrix(matrix, second, units):
    cells = {(x["unit"], x["criterion"]): x["status"] for x in matrix}
    require(len(cells) == len(matrix), "posição repetida na matriz")
    require({u for u, _ in cells} == {u["unit"] for u in units}, "unidades divergentes")
    require(
        len(matrix) == len(units) * len(codes)
        and all(k in codes for _, k in cells),
        "grade de critérios incompleta",
    )
    require(set(cells.values()) <= set(STATES), "classe desconhecida")
    other = {(x["unit"], x["criterion"]): x["revised"] for x in second}
    require(cells == other, "matriz difere da segunda leitura")


def production_events(links, history, units):
    text = {x["event_id"]: x for x in history}
    known = {u["unit"] for u in units}
    events, seen = [], set()
    for link in links:
        if link["scope"] != "production" or link["stratum"] != "base":
            continue
        key = link["event_id"]
        require(key not in seen and key in text, "evento repetido ou sem origem")
        require(link["observation"] in known, "evento sem auditoria")
        seen.add(key)
        row = text[key]
        wording = re.sub(r"\W", "", plain(row["finding"]))
        events.append(
            dict(
                event=key,
                unit=link["observation"],
                criteria={i.rsplit(".", 1)[0] for i in link["indicators"].split()},
                wording=wording,
                record=(link["observation"], row["candidate_site"], wording, link["indicators"]),
                pdf=row["sources"].split(" p.")[0],
            )
        )
    return events


def distinct_events(events):
    """Cópias do mesmo registro em PDFs diferentes contam uma vez.

    Linhas iguais dentro de um mesmo PDF podem ser unidades diferentes e ficam.
    """
    per_pdf = defaultdict(Counter)
    for e in events:
        per_pdf[e["record"]][e["pdf"]] += 1
    return Counter({k: max(v.values()) for k, v in per_pdf.items()})


def same_registers(a, b):
    """Mesmos registros, tolerando o que a extração truncou em uma das cópias."""
    small, large = sorted((a, b), key=len)
    if not small:
        return not large
    return all(any(x.startswith(y) or y.startswith(x) for y in large) for x in small)


def compute(data, rules):
    matrix, second, units = data["matrix"], data["second"], data["units"]
    check_matrix(matrix, second, units)
    events = production_events(data["links"], data["history"], units)
    by_unit = defaultdict(Counter)
    texts = defaultdict(dict)
    registers = defaultdict(set)
    for e in events:
        registers[e["unit"]].add(e["wording"])
    for x in second:
        by_unit[x["unit"]][x["revised"]] += 1
        texts[x["unit"]][x["criterion"]] = (x["passage"], x["revised"])

    seen, duplicate = defaultdict(list), {}
    for u in sorted(units, key=lambda u: u["unit"]):
        body = tuple(sorted(texts[u["unit"]].items()))
        if any(t for _, (t, _) in body):
            # Mesmo texto não basta: classes e registros também precisam coincidir.
            originals = seen[u["year"], u["version"], body]
            for other in originals:
                if same_registers(registers[u["unit"]], registers[other]):
                    duplicate[u["unit"]] = other
                    break
            else:
                originals.append(u["unit"])

    favorable = [
        x
        for x in second
        if x["revised"] == "SE" and FAVORABLE.search(plain(x["passage"]))
    ]
    flagged = Counter(x["unit"] for x in favorable)
    distinct = distinct_events(events)
    raw_n = Counter(e["unit"] for e in events)
    distinct_n = Counter()
    for record, n in distinct.items():
        distinct_n[record[0]] += n

    audits = []
    for u in sorted(units, key=lambda u: (u["year"], u["name"], u["unit"])):
        k = u["unit"]
        audits.append(
            dict(
                unit=k,
                name=u["name"],
                group=group_of(u["name"], rules),
                year=u["year"],
                version=u["version"],
                **metrics(by_unit[k]),
                events=raw_n[k],
                distinct_events=distinct_n[k],
                duplicate_of=duplicate.get(k, ""),
                se_favorable=flagged[k],
            )
        )

    unique = [a for a in audits if not a["duplicate_of"]]
    total = sum((by_unit[a["unit"]] for a in audits), Counter())
    total_unique = sum((by_unit[a["unit"]] for a in unique), Counter())

    years = []
    for y, v in sorted({(a["year"], a["version"]) for a in unique}):
        sub = [a for a in unique if (a["year"], a["version"]) == (y, v)]
        count = sum((by_unit[a["unit"]] for a in sub), Counter())
        years.append(dict(year=y, version=v, audits=len(sub), **metrics(count)))

    kept = {a["unit"] for a in unique}
    criteria = []
    for k in codes:
        count = Counter(x["status"] for x in matrix if x["criterion"] == k and x["unit"] in kept)
        with_event = {e["unit"] for e in events if k in e["criteria"] and e["unit"] in kept}
        criteria.append(
            dict(criterion=k, **metrics(count), audits_with_register=len(with_event))
        )
    criteria.sort(key=lambda r: (-r["audits_with_register"], -r["NC"], r["criterion"]))

    total_events = sum(a["distinct_events"] for a in unique)
    groups = []
    for g in sorted({a["group"] for a in unique}):
        sub = [a for a in unique if a["group"] == g]
        count = sum((by_unit[a["unit"]] for a in sub), Counter())
        n = sum(a["distinct_events"] for a in sub)
        groups.append(
            dict(
                group=g,
                audits=len(sub),
                spellings=len({a["name"] for a in sub}),
                distinct_events=n,
                event_share_pct=pct(n, total_events),
                **metrics(count),
            )
        )
    groups.sort(key=lambda r: (-r["distinct_events"], r["group"]))

    labels = sum(bool(x["label"].strip()) for x in data["blind"])
    checks = [
        ("matriz", "28 critérios por auditoria, igual à segunda leitura", "ok", f"{len(matrix)} posições"),
        ("registros", "eventos únicos, com origem e auditoria", "ok", f"{len(events)} eventos"),
        ("auditorias", "mesmos textos, classes e registros excluídos", "ok", f"{len(duplicate)} repetidas"),
        ("grupos", "grafias unificadas por tabela versionada", "ok", f"{len(groups)} grupos"),
        (
            "classificacao",
            "acurácia contra referência humana",
            "ok" if labels == len(data["blind"]) else "nao_medido",
            f"{labels} de {len(data['blind'])} posições rotuladas",
        ),
    ]
    summary = dict(
        synthesis=data["synthesis"],
        audits=len(audits),
        audits_unique=len(unique),
        events=len(events),
        events_distinct=sum(distinct.values()),
        events_distinct_unique_audits=total_events,
        states={s: total_unique[s] for s in STATES},
        coverage_pct=metrics(total_unique)["coverage_pct"],
        observed_balance=metrics(total_unique)["observed_balance"],
        se_favorable=len(favorable),
        blind_labelled=labels,
        blind=len(data["blind"]),
    )
    tables = dict(
        audits=audits,
        by_year=years,
        criteria=criteria,
        groups=groups,
        sensitivity=sensitivity(total, "todas as auditorias")
        + sensitivity(total_unique, "sem repetidas"),
        checks=[dict(block=a, check=b, status=c, detail=d) for a, b, c, d in checks],
        se_review=[
            {k: x[k] for k in ("unit", "name", "year", "criterion", "reason", "sources", "passage")}
            for x in favorable
        ],
    )
    return summary, tables


def table(rows, keys):
    out = ["| " + " | ".join(keys) + " |", "|" + " --- |" * len(keys)]
    for r in rows:
        out.append("| " + " | ".join("-" if r[k] is None else str(r[k]) for k in keys) + " |")
    return "\n".join(out)


def report(summary, tables):
    s = summary
    return "\n\n".join(
        [
            "# Resultados consolidados",
            f"Síntese `{s['synthesis']}`. {s['audits_unique']} auditorias sem repetição "
            f"(de {s['audits']}), {s['events_distinct_unique_audits']} registros distintos de NC.",
            f"Cobertura documental: {s['coverage_pct']}% das posições têm C ou NC. "
            f"Saldo observado entre elas: {s['observed_balance']}. SE não entra no saldo.",
            "Acurácia da classificação: "
            f"{s['blind_labelled']} de {s['blind']} posições cegas rotuladas. "
            "Os números descrevem o que os relatórios registram, com a classificação automática.",
            "## Sensibilidade à regra de SE",
            table(tables["sensitivity"], ["scenario", "rule", "score"]),
            "## Critérios com mais auditorias com registro de NC",
            table(tables["criteria"][:10], ["criterion", "audits_with_register", "C", "NC", "SE", "coverage_pct"]),
            "## Grupos",
            table(tables["groups"][:10], ["group", "audits", "distinct_events", "event_share_pct", "coverage_pct"]),
            "## Por ano e versão da norma",
            "Versões diferentes não são comparáveis e a cobertura varia. Não ler como tendência.",
            table(tables["by_year"], ["year", "version", "audits", "coverage_pct", "observed_balance"]),
            "## Controles",
            table(tables["checks"], ["block", "check", "status", "detail"]),
        ]
    ) + "\n"


def build(edition, rules_path=GROUPS):
    """Publica edition/results/<hash>/. Mesmas entradas geram o mesmo hash."""
    summary, tables = compute(load(edition), read(rules_path))
    dest = edition / "results"
    dest.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir()
        for name, rows in tables.items():
            if rows:
                write(stage / (name + ".csv"), rows, list(rows[0]))
        (stage / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8", newline="\n"
        )
        (stage / "RESULTADOS.md").write_text(report(summary, tables), encoding="utf8", newline="\n")
        files = {p.name: digest(p) for p in sorted(stage.iterdir())}
        (stage / "manifest.json").write_text(
            json.dumps(
                dict(files=files, code=text_digest(Path(__file__)), rules=text_digest(rules_path)),
                sort_keys=True,
            ),
            encoding="utf8",
        )
        stamp = digest(stage / "manifest.json")[:16]
        final = dest / stamp
        if not final.exists():
            stage.rename(final)
    folder = dest / stamp
    manifest = json.loads((folder / "manifest.json").read_bytes())
    for name, expected in manifest["files"].items():
        require(digest(folder / name) == expected, "saída alterada " + name)
    (dest / "LATEST").write_text(stamp)
    return folder
