"""Diagnóstico de recuperação temática. Mantém decisões e escores imutáveis."""

import re
from collections import Counter, defaultdict

from .domain import norm
from .evidence_review import digest, sentences
from .organization_analysis import period
from .storage import read, write

# Cada expansão só atua dentro do critério e versão do catálogo.
EXTRA = {
    "Métricas de melhoria": r"indicador.{0,60}melhor|melhor.{0,60}indicador",
    "Atuação de representantes": r"sindicat.{0,65}(reun|atu|homolog|represent|particip)|homolog.{0,50}sindicat",
    "Diálogo comunitário": r"(canal|canais|meios?).{0,35}comunica|telefon|dialogo",
    "Divulgação de canais": r"(canal|canais|telefone).{0,80}(dispon|divulg|extern)|(divulg|dispon).{0,60}(canal|canais|telefone)",
    "Acesso ao canal de queixas": r"ouvidoria|mecanismo.{0,40}(queix|reclam)|disque.denun",
    "Planejamento de resíduos": r"plan.{0,60}(resid|pcrs)|\bpgrs\b",
    "Adubação orientada": r"fertili.{0,60}recomenda|recomenda.{0,60}(fertili|adub)",
    "Logística de agroquímicos": r"transport.{0,80}(quimic|defensiv)|(quimic|defensiv).{0,80}transport",
    "Origem de sementes adquiridas": r"sement.{0,80}(compr|font|nota|registr|adquir)|(compra|nota fiscal|adquir).{0,60}sement",
    "Vigilância institucional": r"\b(indea|embrapa)\b|orgaos de pesquisa",
    "Conhecimento jurídico": r"conhec.{0,60}(requisit|legi)|assessoria juridica|registro legal",
    "Discriminação": r"discrimin",
    "Conversão de áreas naturais desde 2016": r"2016|conversao de area",
    "Baixa cobertura nativa": r"(vegetacao|nativa|cobertura).{0,80}\d+\s*%",
    "Recomposição ciliar": r"recuperacao|remocao|restauracao",
    "Prescrição e uso": r"receituario|prescrit",
    "Abrangência e transparência": r"abrang",
    "Alternância de culturas": r"safrinha|rotac",
    "Redução do paraquate": r"paraquat.{0,90}(reemplaz|transic|alternativ|substitu)",
    "Módulo de transição do paraquate": r"reemplaz|transic|alternativ.{0,60}paraquat",
    "Controle erosivo": r"erosao|erosiv",
    "Diagnóstico para melhorias": r"diagnostic|aspecto.{0,80}melhor|base para monitor",
    "Equidade na remuneração": r"salari.{0,80}distin|distin.{0,80}salari",
    "Capacitação trabalhista": r"capacita|treina",
    "Respeito sociocultural": r"povos indigenas|comunidades tradicionais",
    "Proteção na pulverização aérea": r"(aplicacao|pulverizacao) aerea",
    "Tratamento de queixas": r"(queix|reclam|denunc).{0,70}(tratad|investig)|(tratad|investig).{0,70}(queix|reclam|denunc)",
    "Recarga e escoamento": r"recarga|escoamento",
    "Compatibilidade com vizinhos": r"vizinh",
    "Inventário de combustível": r"abastecimento|diesel",
    "Plano de conservação": r"plano de (manejo|preservacao|conservacao)",
    "Direito de ocupação": r"arrenda(miento|mento)|matricula",
    "Gestão dos riscos": r"gestao de riscos|riscos.{0,60}(medida|control|mitig)",
    "Conversão e proteção desde 2009": r"2009",
    "Manejo integrado": r"manejo integrado",
    "Comunicação de novas ocorrências": r"informado.{0,50}(praga|doenca)|reportar",
}


def search(parts, r):
    a, b, t = r["pattern_a"], r["pattern_b"], r["topic"]
    old = new = ""
    for quote, s in parts:
        hit = re.search(a, s) and re.search(b, s)
        if hit and not old:
            old = quote
        if t == "Clima na aplicação":
            hit = hit and re.search(r"\b(clima|meteorolog|ventos?\b|umidade)", s)
        if t == "Baixa cobertura nativa":
            hit = hit and re.search(r"\d+\s*%|por cento", s)
        if not new and (hit or (t in EXTRA and re.search(EXTRA[t], s))):
            new = quote
        if old and new:
            break
    return old, new


def score(rows, method, version, task):
    n = Counter(
        (x["reference"], x[method])
        for x in rows
        if version == "todas" or x["version"] == version
    )
    tp, fp, tn, fn = [
        n[k] for k in (("sim", "sim"), ("nao", "sim"), ("nao", "nao"), ("sim", "nao"))
    ]

    def pct(a, b):
        return round(100 * a / b, 2) if b else ""

    return {
        "task": task,
        "method": method,
        "version": version,
        "n": tp + fp + tn + fn,
        "uncertain": n.total() - tp - fp - tn - fn,
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": pct(tp, tp + fp),
        "recall": pct(tp, tp + fn),
        "f1": pct(2 * tp, 2 * tp + fp + fn),
    }


def test_register(events, topics, history):
    files = defaultdict(set)
    docs = defaultdict(set)
    for row in read(history / "event_sources.csv"):
        files[row["event_id"]].add(row["pdf"])
    # Mesmo critério pai conhecido. O código do indicador é removido antes da busca.
    grouped = defaultdict(set)
    for x in events:
        if x["subset"] != "recorte":
            continue
        s = re.sub(r"\b\d+\.\d+\.\d+(?:\.\d+)*\b", "", norm(x["finding"])).strip()
        if not s:
            continue
        docs[digest(s)].update(files[x["event_id"]])
        for i in x["indicators"].split():
            k = (x["version"], i.rsplit(".", 1)[0])
            if i in topics.get(k, {}):
                grouped[k, s].add(i)
    rows = []
    for ((v, k), s), labels in grouped.items():
        for i, r in topics[v, k].items():
            a, b = search([(s, s)], r)
            rows.append(
                {
                    "text_id": digest(s),
                    "version": v,
                    "criterion": k,
                    "indicator": i,
                    "reference": yes(i in labels),
                    "base": yes(a),
                    "expanded": yes(b),
                    "finding": s,
                }
            )
    neighbors(rows, docs)
    return rows


def yes(v):
    return "sim" if v else "nao"


def classify(x, p, h):
    if x["reason"] == "incluido":
        return "base"
    if x["reason"] != "identidade":
        return x["reason"]
    if (
        h.get("support") != "nome_codigo_mesma_pagina"
        or not p["cert_key"]
        or not p["org_key"]
    ):
        return "identidade"
    return "certificado_data" if period(x["date"]) else "certificado_sem_data"


def expand(root, out, history, events, originals):
    hints = headers(out, originals)
    starts = {r["block_id"]: int(r["start"]) for r in read(out / "versions.csv")}
    profiles = {x["block_id"]: x for x in read(root / "profiles.csv")}
    proof = {x["block_id"]: x for x in read(out / "identity_exclusions.csv")}
    mapping = {}
    for x in read(out / "unit_map.csv"):
        b = x["block_id"]
        p = profiles[b]
        h = proof.get(b, {})
        route = classify(x, p, h)
        # Chave documental, nunca identificador jurídico de empresa.
        key = x["unit"]
        if route == "certificado_data":
            key = digest(
                repr((p["cert_key"], norm(x["date"]), x["version"], p["org_key"]))
            )
        name, np, date, dp = hints.get(b, ("", "", "", ""))
        if x["name"]:
            name = np = ""
        if x["date"]:
            date = dp = ""
        if route in {"identidade", "data", "certificado_sem_data"} and (name or date):
            if (
                (name or x["name"])
                and period(date or x["date"])
                and (name or route != "identidade")
            ):
                route = "contexto_pdf" if np and int(np) < starts[b] else "cabecalho"
                key = digest(repr((b, name, date)))
            elif name:
                route = "nome_sem_data"
        if b in mapping:
            raise ValueError("Bloco repetido")
        mapping[b] = dict(
            **x,
            stratum=route,
            certificate=p["cert_key"],
            pages=h.get("pages", ""),
            observation=key,
            header_name=name,
            name_page=np,
            header_date=date,
            date_page=dp,
        )
    src = {x["source_id"]: x["block_hint"] for x in read(history / "sources.csv")}
    refs = defaultdict(set)
    for x in read(history / "event_sources.csv"):
        refs[x["event_id"]].add(src[x["source_id"]])
    links = []
    for x in events:
        bs = sorted(refs[x["event_id"]])
        keys = {mapping.get(b, {}).get("observation", "") for b in bs}
        key = next(iter(keys)) if len(keys) == 1 else ""
        route = (
            mapping[bs[0]]["stratum"]
            if key
            else "multiplos"
            if len(keys) > 1
            else "sem_vinculo"
        )
        links.append(
            {
                "event_id": x["event_id"],
                "scope": x["scope"],
                "subset": x["subset"],
                "stratum": route,
                "observation": key,
                "reason": "|".join(
                    sorted({mapping.get(b, {}).get("stratum", "sem_bloco") for b in bs})
                ),
                "blocks": "|".join(bs),
                "indicators": x["indicators"],
            }
        )
    if len({x["event_id"] for x in links}) != len(events):
        raise ValueError("Evento repetido")
    return list(mapping.values()), links


def build(root, history, originals, reference=None, confirmation=None):
    out = root / "full_review"
    topics = defaultdict(dict)
    for r in read(out / "topics.csv"):
        topics[r["version"], r["criterion_id"]][r["indicator"]] = r
    ref = {x["item"]: x for x in read(reference)} if reference else {}
    audit = []
    sample = []
    seen = set()
    for x in read(out / "semantic.csv"):
        if x["route"] != "screen":
            continue
        parts = sentences(x)
        v, k, b = x["version"], x["criterion_id"], x["block_id"]
        for i, r in topics[v, k].items():
            item = digest(repr((b, i, v, x["passage"])))
            if item in seen:
                raise ValueError("Indicador repetido")
            seen.add(item)
            old, new = search(parts, r)
            row = {
                "item": item,
                "block_id": b,
                "pdf": x["pdf"],
                "page": x["marker_page"],
                "version": v,
                "criterion": k,
                "indicator": i,
                "topic": r["topic"],
                "base": yes(old),
                "expanded": yes(new),
                "quote": new,
                "previous_quote": old if not new else "",
            }
            audit.append(row)
            if item in ref:
                a = ref[item]
                if (
                    any(
                        a.get(t, row[t]) != row[t]
                        for t in ("block_id", "indicator", "version")
                    )
                    or a.get("passage", x["passage"]) != x["passage"]
                ):
                    raise ValueError("Referência desalinhada")
                sample.append(
                    dict(
                        **row,
                        reference=a["reference"],
                        basis=a["basis"],
                        reviewer=a["reviewer"],
                    )
                )
    signals = read(out / "signals.csv")
    if (
        len(sample) != len(ref)
        or len(audit) != len(signals)
        or {(r["block_id"], r["indicator"], r["version"]) for r in audit}
        != {(r["block_id"], r["indicator"], r["version"]) for r in signals}
    ):
        raise ValueError("Cobertura divergente")
    check = confirm(out, root, confirmation, {r["item"]: r for r in audit})
    events = read(out / "action_history.csv")
    proxy = test_register(events, topics, history)
    mapping, links = expand(root, out, history, events, originals)
    observations = summarize_links(out, mapping, links)
    metrics = [
        score(rows, m, v, t)
        for t, rows in [
            ("verificacao", check),
            ("amostra", sample),
            ("registro", proxy),
        ]
        if rows
        for m in (
            ("base", "expanded", "hybrid") if t == "registro" else ("base", "expanded")
        )
        for v in ("todas", "3.1", "4.0")
    ]
    for name, rows in [
        ("retrieval", audit),
        ("observations", observations),
        (
            "sample_diagnostics",
            [
                dict(r, task=t)
                for t, group in [("amostra", sample), ("verificacao", check)]
                for r in group
            ],
        ),
        ("register_test", proxy),
        ("extended_profiles", mapping),
        ("event_links", links),
        ("diagnostics", metrics),
    ]:
        write(out / (name + ".csv"), rows, list(rows[0]) if rows else ["item"])
    return {
        "metrics": metrics,
        "changes": Counter(x["base"] + "_" + x["expanded"] for x in audit),
        "strata": Counter(x["stratum"] for x in mapping),
        "production": Counter(
            x["stratum"] for x in links if x["scope"] == "production"
        ),
    }


NAME = re.compile(
    r"(?:organização auditada nome do cliente |client.s details name |nombre empresa: |nome da organização: |nome da fazenda / grupo )(.{3,145}?)(?= telefone nome | nome do titular| c[bB].s client| contacto| país:| rtrs\.repo| cpf:| cnpj:)",
    re.IGNORECASE,
)
DATE = re.compile(
    r"\bdata(?:s)? (?:da |de |primeira |segunda |terceira |quarta )?auditoria(?: de vigilância)?\s*:?\s*((?:\d{1,2}(?:/\d{1,2}(?:/20\d\d)?)? (?:a |e |à )?){0,3}\d{1,2}/\d{1,2}/20\d\d(?: (?:e )?\d{1,2}/\d{1,2}/20\d\d)?)\b",
    re.IGNORECASE,
)


def extract(pages):
    names = {}
    dates = {}
    years = {}
    for page, text in pages:
        text = " ".join(text.split())
        for m in NAME.finditer(text):
            name = m[1].strip()
            if not re.search(
                r"(?i)@|\d{3}|país:|endereço|telefone|contato|padrões|cpf|cnpj|fazem parte",
                name,
            ):
                names[norm(name)] = (name, str(page))
        for m in re.finditer(
            r"(?i)fecha auditor[ií]a:? ([0-9 ,]+(?:y|al) \d{1,2} de [a-z]+ de 20\d\d)",
            text,
        ):
            dates[norm(m[1])] = (m[1], str(page))
        for m in re.finditer(r"(?i)auditoria de vigilância (?:- )?(20\d\d) Nº", text):
            years[m[1]] = (m[1], str(page))
        for m in DATE.finditer(text):
            dates[norm(m[1])] = (m[1], str(page))
    name, np = next(iter(names.values())) if len(names) == 1 else ("", "")
    if not dates:
        dates = years
    date, dp = next(iter(dates.values())) if len(dates) == 1 else ("", "")
    return name, np, date, dp


def headers(out, originals):
    import fitz

    from .page_verify import locate

    by_id = {x["block_id"]: x for x in read(out / "versions.csv")}
    blocks = defaultdict(list)
    for row in read(out / "unit_map.csv"):
        if row["reason"] in ("data", "identidade") and (
            not row["name"] or not row["date"]
        ):
            b = row["block_id"]
            blocks[b.split("#")[0]].append(b)
    paths = locate(originals, set(blocks))
    result = {}
    for uid, ids in blocks.items():
        with fitz.open(paths[uid]) as doc:
            for b in ids:
                start, end = int(by_id[b]["start"]), int(by_id[b]["end"])
                result[b] = extract(
                    (j, doc[j - 1].get_text())
                    for j in range(start, min(end, len(doc)) + 1)
                )
                if not result[b][0] and start > 1:
                    title, page, _, _ = extract(
                        (j, doc[j - 1].get_text()) for j in range(1, min(4, start))
                    )
                    if title:
                        result[b] = (title, page, *result[b][2:])
    return result


def grams(s):
    t = " ".join(re.findall(r"[a-z]+", norm(s)))
    return {t[j : j + 4] for j in range(len(t) - 3)}


def neighbors(rows, docs):
    # Exclusão de todo PDF compartilhado e de textos quase idênticos.
    blocks = defaultdict(lambda: defaultdict(list))
    for x in rows:
        blocks[x["version"], x["criterion"]][x["text_id"]].append(x)
    for group in blocks.values():
        features = {h: grams(items[0]["finding"]) for h, items in group.items()}
        for h, items in group.items():
            best = 0
            closest = ""
            for other in sorted(group):
                if (
                    h == other
                    or not docs[h]
                    or not docs[other]
                    or docs[h] & docs[other]
                ):
                    continue
                a, b = features[h], features[other]
                similarity = 2 * len(a & b) / max(1, len(a) + len(b))
                if 0.24 <= similarity < 0.80 and similarity > best:
                    best, closest = similarity, other
            votes = {
                x["indicator"]
                for x in group.get(closest, [])
                if x["reference"] == "sim"
            }
            for x in items:
                x.update(
                    neighbor=closest,
                    dice=round(best, 4),
                    hybrid=yes(x["expanded"] == "sim" or x["indicator"] in votes),
                    documents="|".join(sorted(docs[h])),
                )


def summarize_links(out, mapping, links):
    from .domain import codes
    from .organization_analysis import reconcile

    members = defaultdict(list)
    by_block = defaultdict(dict)
    dates = defaultdict(set)
    counts = Counter(
        x["observation"]
        for x in links
        if x["scope"] == "production" and x["observation"]
    )
    for x in mapping:
        if x["observation"]:
            members[x["observation"]].append(x)
            dates[signature(x)].add(x["observation"])
    for x in read(out / "semantic.csv"):
        by_block[x["block_id"]][x["criterion_id"]] = x
    rows = []
    for key, group in members.items():
        x = group[0]
        values = Counter(
            reconcile([by_block[g["block_id"]][code] for g in group])[0]
            for code in codes
        )
        rows.append(
            {
                "observation": key,
                "stratum": x["stratum"],
                "version": x["version"],
                "name": x["name"] or x["header_name"],
                "date": x["date"] or x["header_date"],
                "certificate": x["certificate"],
                "same_name_date": yes(len(dates[signature(x)]) > 1),
                "blocks": len(group),
                "pdfs": "|".join(sorted({r["pdf"] for r in group})),
                "events": counts[key],
                **{k: values[k] for k in ("C", "NC", "SE", "NA", "U")},
            }
        )
    return rows


def signature(x):
    return (
        re.sub("[^a-z0-9]", "", norm(x["name"] or x["header_name"])),
        norm(x["date"] or x["header_date"]),
        x["version"],
    )


def confirm(out, root, source, lookup):
    if source and source.resolve().parent == out.resolve():
        raise ValueError("Guarde a segunda referência fora de full_review")
    blocked = {x["pdf"] for x in read(out / "blind_sample.csv")}
    blocked.update(
        x["pdf"] for x in read(out / "versions.csv") if x["previous"] == "4.0"
    )
    if (root / "model_conditions.csv").exists():
        blocked.update(x["pdf"] for x in read(root / "model_conditions.csv"))
    texts = read(out / "semantic.csv")
    excluded = {norm(x["passage"]) for x in texts if x["pdf"] in blocked}
    used = set()
    rows = []
    labels = {}
    for r in read(source) if source else []:
        if (
            r["item"] in labels
            or not r["basis"].strip()
            or not r["reviewer"].strip()
            or r["reference"] not in {"sim", "nao", "incerto"}
        ):
            raise ValueError("Segunda referência inválida")
        labels[r["item"]] = r
    rules = read(out / "topics.csv")
    for x in sorted(
        texts, key=lambda x: digest("confirm1" + x["block_id"] + x["criterion_id"])
    ):
        s = x["passage"]
        if (
            x["route"] != "screen"
            or x["pdf"] in blocked
            or x["pdf"] in used
            or norm(s) in excluded
            or not 60 <= len(s) <= 420
        ):
            continue
        r = min(
            (
                t
                for t in rules
                if t["version"] == x["version"]
                and t["criterion_id"] == x["criterion_id"]
            ),
            key=lambda t: digest("confirm1" + x["block_id"] + t["indicator"]),
        )
        used.add(x["pdf"])
        excluded.add(norm(s))
        key = digest(repr((x["block_id"], r["indicator"], x["version"], s)))
        base = {
            k: lookup[key][k]
            for k in (
                "item",
                "block_id",
                "pdf",
                "version",
                "criterion",
                "page",
                "indicator",
                "topic",
            )
        }
        rows.append(dict(**base, passage=s, reference="", basis="", reviewer=""))
    results = []
    for row in rows:
        k = row["item"]
        if k in labels:
            a = labels[k]
            if any(
                row[t] != a[t]
                for t in ("passage", "pdf", "indicator", "version", "block_id")
            ):
                raise ValueError("Segunda amostra desalinhada")
            results.append(
                dict(
                    **lookup[k],
                    reference=a["reference"],
                    basis=a["basis"],
                    reviewer=a["reviewer"],
                )
            )
    if len(results) != len(labels):
        raise ValueError("Itens fora da segunda amostra")
    write(out / "confirmation_blind.csv", rows, list(rows[0]) if rows else ["item"])
    return results
