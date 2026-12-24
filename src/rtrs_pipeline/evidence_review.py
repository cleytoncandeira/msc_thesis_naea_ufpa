"""Recuperação por indicador e avaliação cega de pistas documentais."""

import hashlib
import re
from collections import Counter, defaultdict

from .conditions import QUESTIONS
from .domain import norm
from .full_review import catalog
from .storage import read, write

# Relações de busca bidirecionais. Nunca cruzar blocos.
PAIRS = """1.1 1.2 2.2 2.5
1.3 4.1 4.3
2.1 2.2 2.4 2.5
2.2 2.3 3.4
2.3 5.5 5.9
3.1 3.2 3.3 3.4
3.2 1.2 4.1
4.1 4.4 4.5 5.2
4.2 5.5 5.6
4.3 5.1 5.3
4.5 5.1 5.2
5.4 5.5 5.6 5.7 5.8 5.9
5.9 5.10 5.11"""
NEAR = defaultdict(set)
for line in PAIRS.splitlines():
    for code in line.split():
        NEAR[code].update(set(line.split()) - {code})

# Assinaturas de busca, sem pressupor polaridade ou cumprimento.
WATER = r"hidrograf|hidric|cursos? d.{0,3}agua|\brios?\b|nascentes?"
MAP = r"\bmapa|cartograf|mapeamento"
RIVER = r"\bcilia|margens|margem|riparia"
PARTS = {
    "4.5.1": {
        "mapa": MAP,
        "vegetacao": "vegetacao nativa|mata nativa",
        "producao": "area.{0,15}(?:produ|agric|cultiv|plantio|lavoura)",
        "agua": WATER,
    },
    "4.5.2": {
        "plano": "plano|programa",
        "flora": "flora|vegetacao nativa",
        "fauna": "fauna|vida silvestre",
        "execucao": "implement|execu|realiz|implant",
        "monitoramento": "monitor|acompanh",
    },
    "4.5.3": {
        "especies": "ameac|extincao|rara",
        "temporarias": "temporar|migratori",
        "caca": "caca",
        "coleta": "coleta|captura",
    },
    "5.2.1": {
        "cartografia": MAP,
        "rede": "toda.{0,30}(?:rede|hidrograf)|todos os (?:rios|cursos)|totalidade.{0,30}hidric",
        "margens": RIVER,
    },
    "5.2.2": {
        "retirada": "remocao|retirada|suprim|supressao|desmat",
        "plano": "plano|programa|prad",
        "calendario": "cronograma|calendario|prazo",
        "execucao": "implement|execu|implant|em andamento",
    },
}
ANCHORS = {
    "4.5.1": MAP,
    "4.5.2": "conserv|preserv|fauna|flora|vida silvestre|vegetacao nativa",
    "4.5.3": "especie|fauna|caca|flora|silvestre",
    "5.2.1": WATER + "|" + RIVER,
    "5.2.2": RIVER,
}


def sentences(x):
    return [
        (t, norm(t))
        for t in re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ0-9])", x["passage"])
        if t.strip()
    ]


def locate(candidates, patterns):
    for r, parts in candidates:
        for quote, s in parts:
            if all(re.search(p, s) for p in patterns):
                return r["criterion_id"], r["marker_page"], quote
    return "", "", ""


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def evaluate(sample, decisions, predictions):
    gold = {}
    for r in decisions:
        key = r["item"]
        if (
            key not in sample
            or key in gold
            or r["reference"] not in {"sim", "nao", "incerto"}
            or not r["reviewer"].strip()
            or not r["basis"].strip()
        ):
            raise ValueError("Referência inválida ou duplicada")
        gold[key] = r["reference"]
    pairs = [(v, predictions[k]) for k, v in gold.items() if v != "incerto"]
    return {
        "reviewed": len(gold),
        "scorable": len(pairs),
        "agreement": sum(a == b for a, b in pairs) / len(pairs) if pairs else None,
        "confusion": dict(Counter(a + "_" + b for a, b in pairs)),
    }


def question_bank(rules):
    import csv
    from pathlib import Path

    bank = defaultdict(dict)
    with Path(__file__).with_name("questions.csv").open(encoding="utf8") as f:
        for x in csv.DictReader(f, delimiter=";"):
            p = x["pattern"]
            if re.search(p, "") or x["aspect"] in bank[x["topic"]]:
                raise ValueError("Pergunta repetida ou vazia")
            bank[x["topic"]][x["aspect"]] = p
    result = {}
    for rule in rules:
        i = rule["indicator"]
        if i in PARTS:
            specs = [
                (n, QUESTIONS[i][n], (ANCHORS[i], pat)) for n, pat in PARTS[i].items()
            ]
        else:
            specs = [
                (aspect, "O relato aborda " + aspect + "?", (rule["pattern_a"], pat))
                for aspect, pat in bank[rule["topic"]].items()
            ]
        if len(specs) < 2:
            raise ValueError("Indicador sem decomposição " + i)
        result[rule["version"], i] = specs
    return result


def coverage(details, bank, blocks, out):
    expected = Counter()
    for block in blocks.values():
        x = next(iter(block.values()))
        if x["route"] == "screen":
            expected[x["version"]] += 1
    seen = set()
    stats = defaultdict(Counter)
    for r in details:
        key = r["block_id"], r["indicator"], r["condition"]
        if key in seen:
            raise ValueError("Pergunta repetida no bloco")
        seen.add(key)
        stats[r["version"], r["indicator"]][r["route"]] += 1
    summary = []
    for (v, i), specs in bank.items():
        c = stats[v, i]
        if c.total() != expected[v] * len(specs):
            raise ValueError("Cobertura incompleta")
        summary.append(
            {
                "version": v,
                "indicator": i,
                "blocks": expected[v],
                "questions": len(specs),
                "processed": c.total(),
                "direct": c["direto"],
                "support_only": c["apoio"],
                "no_hit": c["sem_pista"],
            }
        )
    write(out / "component_coverage.csv", summary, list(summary[0]))
    return {
        "catalog": dict(Counter(v for v, i in bank)),
        "eligible_blocks": expected,
        "processed_pairs": sum(x["blocks"] for x in summary),
        "processed_questions": len(seen),
        "without_hits": sum(
            not (x["direct"] or x["support_only"]) and x["blocks"] > 0 for x in summary
        ),
    }


def build(root, reference=None):
    out = root / "full_review"
    if reference and reference.resolve().parent == out.resolve():
        raise ValueError("Guarde a referência fora de full_review")
    blocks = defaultdict(dict)
    for x in read(out / "semantic.csv"):
        blocks[x["block_id"]][x["criterion_id"]] = x
    model_file = root / "model_conditions.csv"
    prior = {}
    if model_file.is_file():
        for r in read(model_file):
            key = (r["block_id"], r["indicator"], r["condition"])
            if key in prior:
                raise ValueError("Piloto duplicado")
            prior[key] = r
    pilot = {x["pdf"] for x in read(out / "versions.csv") if x["previous"] == "4.0"}
    pilot.update(r["pdf"] for r in prior.values())
    seen_text = {
        norm(x["passage"])
        for block in blocks.values()
        for x in block.values()
        if x["pdf"] in pilot
    }
    rules = defaultdict(list)
    topics = catalog()
    bank = question_bank(topics)
    for t in topics:
        rules[t["version"], t["criterion_id"]].append(t)
    hits = []
    details = []
    strata = defaultdict(list)
    predictions = {}
    parts_count = Counter()
    for b, block in blocks.items():
        chunks = {k: (x, sentences(x)) for k, x in block.items()}
        for k, x in block.items():
            if x["route"] != "screen":
                continue
            direct = [chunks[k]]
            other = [
                chunks[t]
                for t in sorted(NEAR[k])
                if t in chunks
                and block[t]["status"] != "SE"
                and norm(block[t]["passage"]) != norm(x["passage"])
            ]
            for rule in rules[x["version"], k]:
                i = rule["indicator"]
                base = {
                    "block_id": b,
                    "pdf": x["pdf"],
                    "version": x["version"],
                    "criterion": k,
                    "page": x["marker_page"],
                    "indicator": i,
                    "topic": rule["topic"],
                }
                if x["proposal"] == "tema_parcial":
                    pats = (rule["pattern_a"], rule["pattern_b"])
                    _, _, q = locate(direct, pats)
                    src, p, z = locate(other, pats)
                    mode = (
                        "ambos"
                        if q and z
                        else "direto"
                        if q
                        else "cruzado"
                        if z
                        else "sem_par"
                    )
                    key = digest(repr((b, i, x["version"], x["passage"])))
                    hits.append(
                        {
                            **base,
                            "route": mode,
                            "direct": q,
                            "other": src,
                            "other_page": p,
                            "support": z,
                            "item": key,
                        }
                    )
                    predictions[key] = "sim" if q else "nao"
                    if x["pdf"] not in pilot and norm(x["passage"]) not in seen_text:
                        strata[x["version"], k].append(
                            {
                                **base,
                                "item": key,
                                "passage": x["passage"],
                                "reference": "",
                                "reviewer": "",
                                "basis": "",
                            }
                        )
                for name, question, pats in bank[x["version"], i]:
                    _, _, q = locate(direct, pats)
                    src, p, z = locate(other, pats)
                    state = "direto" if q else "apoio" if z else "sem_pista"
                    parts_count[state] += 1
                    old = prior.get((b, i, name), {}) if x["version"] == "4.0" else {}
                    details.append(
                        {
                            **base,
                            "condition": name,
                            "pilot_answer": old.get("answer", ""),
                            "pilot_quote": old.get("principal", ""),
                            "pilot_cross": old.get("cruzada", ""),
                            "flag": "conferir_sim"
                            if state == "sem_pista" and old.get("answer") == "sim"
                            else "",
                            "question": question,
                            "route": state,
                            "direct": q,
                            "other": src,
                            "other_page": p,
                            "support": z,
                        }
                    )
    sample = []
    for group in strata.values():
        used = set()
        for r in sorted(group, key=lambda x: digest("rtrs-v1" + x["item"])):
            if r["pdf"] not in used and norm(r["passage"]) not in seen_text:
                seen_text.add(norm(r["passage"]))
                sample.append(r)
                used.add(r["pdf"])
            if len(used) == 4:
                break
    for name, rows in [
        ("evidence_pairs", hits),
        ("component_review", details),
        ("blind_sample", sample),
    ]:
        write(out / (name + ".csv"), rows, list(rows[0]) if rows else ["item"])
    tally = defaultdict(set)
    for h in hits:
        tally[h["block_id"], h["criterion"]].add(h["route"])
    distribution = Counter(
        "direto"
        if modes & {"ambos", "direto"}
        else "so_cruzado"
        if "cruzado" in modes
        else "sem_par"
        for modes in tally.values()
    )
    return {
        "coverage": coverage(details, bank, blocks, out),
        "positions": distribution,
        "indicator_pairs": Counter(h["route"] for h in hits),
        "components": parts_count,
        "pilot_comparison": Counter(
            r["route"] + "_" + r["pilot_answer"] for r in details if r["pilot_answer"]
        ),
        "sample": len(sample),
        "validation": evaluate(
            {r["item"] for r in sample},
            read(reference) if reference else [],
            predictions,
        ),
    }
