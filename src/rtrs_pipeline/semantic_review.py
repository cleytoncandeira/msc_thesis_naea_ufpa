"""Propostas documentais reversíveis. A unidade é o bloco × critério."""

import hashlib
import re
from collections import Counter, defaultdict

from .domain import norm
from .storage import read, write

# Um fato parcial não demonstra todos os requisitos de um critério.
FACTS = {
    "1.1": "assessoria|consultoria|legisla|requisitos legais",
    "1.2": "matricul|escritura|contrato.{0,16}arrend|registro de imoveis",
    "1.3": "melhoria|monitoramento|indicadores",
    "2.1": "trabalho (?:infantil|forcado|escravo)|discrimin|ass[eé]dio|menores",
    "2.2": "contrato|treinamento|capacitacao",
    "2.3": "epi[s]?\\b|protecao individual|seguranca do trabalho|emergencia",
    "2.4": "associacao|sindica|negociacao coletiva",
    "2.5": "salari|horas extras|jornada|cartoes ponto",
    "3.1": "comunica|dialogo|comunidade",
    "3.2": "indigena|culturai|cultural|litigio|disputa",
    "3.3": "reclama|sugest|queixa|denuncia",
    "3.4": "local|regiao|regional",
    "4.1": "impacto|avaliacao (?:social|ambiental|socioambiental)",
    "4.2": "residuo|queimada|queima |reciclag|vazamento",
    "4.3": "combustivel|combustiveis|diesel|carbono|emissoes",
    "4.4": "desmatamento|conversao|satelite|2009|2016",
    "4.5": "vegetacao|biodiversidade|fauna|silvestre|flora|caca",
    "5.1": "agua|hidric|irrigacao|erosao",
    "5.2": "ciliar|ciliares|margens|cursos? (?:de |d.)?agua|areas umidas",
    "5.3": "solo|rotacao|plantio direto",
    "5.4": "praga|manejo integrado|fitossanitario",
    "5.5": "agroquimico|defensivo|embalage|aplicac",
    "5.6": "estocolmo|roterda|paraquat|banid|proibid",
    "5.7": "biologic",
    "5.8": "praga|invasora|surto",
    "5.9": "deriva|climatic|pulveriza|aplicacao aerea",
    "5.10": "vizinh|adjacente",
    "5.11": "semente",
}
RISK = re.compile(
    r"nao conformidade|\bncs?\b|no entanto|entretanto|porem|ressalva|pendencia|irregular|descumpr|nao (?:foram |foi |ha |sao |e )?(?:apresent|registr|atend|implement|disponibiliz|mant|poss|realiz|control|monitor|comprov|cumpr)|falta de|ausencia de (?:registro|controle|document)"
)


def infer(k, text, version, route, links):
    s = norm(text)
    if links or RISK.search(s):
        return "revisar_registro" if links else "revisar_ressalva"
    if route != "screen":
        return "revisar_escopo"
    if version == "4.0" and re.fullmatch(
        r"informacao correspondente ao criterio: ?"
        + re.escape(k)
        + r" suficientes para demonstrar o cumprimento com a interpretacao nacional brasileira do rtrs v 4\.0\.?",
        s,
    ):
        return "C_declarado"
    if (
        k == "1.2"
        and re.search(FACTS[k], s)
        and re.search(r"direito (?:de|ao) uso da terra", s)
        and re.search("demonstr|evidenci|comprov", s)
        and not re.search(
            r"\b(nao|sem|exceto|parcial|deve|apenas parte|mas|algumas|nenhum|ausencia|falta|precisa|impossivel|necessari[oa])\b",
            s,
        )
    ):
        return "C_documental_proposto"
    if k == "5.6" and re.search(
        r"nao ha (?:o )?uso de agroquimicos listados nas convencoes de estocolmo e roterda",
        s,
    ):
        return "ausencia_uso_restrito"
    if k == "5.10" and re.search("vizinh", s) and "mesmo tipo" in s:
        return "similaridade_vizinhanca"
    if re.search(FACTS[k], s):
        return "tema_parcial"
    return "sem_recorte"


def compact(text):
    return re.sub("[^a-z0-9]", "", norm(text))


def check_pages(records, originals):
    import fitz

    from .page_verify import locate

    by_doc = defaultdict(list)
    for a in records:
        by_doc[a["document_id"]].append(a)
    paths = locate(originals, set(by_doc))
    for uid, items in by_doc.items():
        with fitz.open(paths[uid]) as doc:
            pages = {}
            for a in items:
                n = int(a["page"])
                if n not in pages:
                    pages[n] = compact(doc[n - 1].get_text())
                phrase = compact(a["finding"])
                a["match"] = len(phrase) >= 25 and phrase in pages[n]


def build(root, history, originals):
    out = root / "full_review"
    refs = defaultdict(set)
    for a in read(history / "sources.csv"):
        if (
            a["source"] == "table"
            and a["scope_hint"] == "production"
            and a["block_hint"]
        ):
            for i in a["indicators"].split():
                if re.fullmatch(r"[1-5]\.\d+\.\d+", i):
                    refs[a["block_hint"], i.rsplit(".", 1)[0]].add(a["source_id"])
    lookup = {
        a["source_id"]: a
        for a in read(history / "sources.csv")
        if a["source"] == "table"
        and a["scope_hint"] == "production"
        and a["block_hint"]
    }
    check_pages(lookup.values(), originals)
    versions = {x["block_id"]: x for x in read(out / "versions.csv")}
    rows = []
    groups = defaultdict(list)
    for x in read(root / "results.csv"):
        b, k = x["block_id"], x["criterion_id"]
        v = versions[b]
        links = refs[b, k]
        label = (
            infer(k, x["passage"], v["version"], v["route"], links)
            if x["status"] == "U" and not x["decision"]
            else "preservado"
        )
        records = [lookup[i] for i in sorted(links)]
        if any(a["document_id"] != b.split("#")[0] for a in records):
            raise ValueError("Documento divergente no registro")
        cross = (
            "conflito_C"
            if links and x["status"] == "C"
            else "registro_localizado"
            if any(a["match"] for a in records)
            else "conferir_tabela"
            if links
            else "sem_vinculo"
        )
        key = hashlib.sha256(
            repr(
                (
                    k,
                    v["version"],
                    v["route"],
                    label,
                    tuple(sorted(links)),
                    " ".join(x["passage"].split()),
                )
            ).encode()
        ).hexdigest()
        row = {
            f: x[f]
            for f in [
                "block_id",
                "pdf",
                "marker_page",
                "criterion_id",
                "status",
                "evidence_id",
                "passage",
            ]
        }
        row.update(
            version=v["version"],
            route=v["route"],
            proposal=label,
            cross=cross,
            matched=sum(a["match"] for a in records),
            findings=" | ".join(
                f"p. {a['page']} [{a['indicators']}] {a['finding']} — Correção relatada: {a['action_or_evidence'] or 'sem texto'}"
                for a in records
            ),
            register_sources="|".join(sorted(links)),
            review_key=key,
        )
        rows.append(row)
        if label != "preservado":
            groups[key].append(row)
    positive = defaultdict(list)
    for r in rows:
        r["source_pages"] = ""
        if r["proposal"].startswith("C_"):
            positive[r["block_id"].split("#")[0]].append(r)
    if positive:
        import fitz

        from .page_verify import locate

        paths = locate(originals, set(positive))
        for uid, items in positive.items():
            with fitz.open(paths[uid]) as doc:
                pages = [compact(p.get_text()) for p in doc]
            for r in items:
                needle = compact(r["passage"])
                r["source_pages"] = " ".join(
                    str(i) for i, t in enumerate(pages, 1) if needle and needle in t
                )
                if not r["source_pages"]:
                    raise ValueError(
                        "Proposta positiva sem localização no PDF " + r["pdf"]
                    )
    reg = {x["block_id"]: x for x in read(root / "registry.csv")}
    stats = defaultdict(Counter)
    for r in rows:
        a = reg[r["block_id"]]
        org = (
            a["org_key"]
            if a["review"] in {"associacao_observada", "sem_codigo_padronizado"}
            else ""
        )
        counts = stats[org, a["review"], r["version"], r["route"]]
        counts["positions"] += 1
        counts["U"] += r["status"] == "U"
        counts["U_register"] += r["status"] == "U" and r["matched"] > 0
        counts["C_register"] += r["cross"] == "conflito_C"
        counts["declared"] += r["proposal"] == "C_declarado"
        counts["land"] += r["proposal"] == "C_documental_proposto"
    table = [
        {"org_key": k, "identity": a, "version": v, "route": t, **c}
        for (k, a, v, t), c in sorted(stats.items())
    ]
    write(out / "semantic_organizations.csv", table, list(table[0]))
    queue = [
        dict(g[0], positions=len(g), documents=len({x["pdf"] for x in g}))
        for g in groups.values()
    ]
    queue.sort(
        key=lambda a: (
            not a["proposal"].startswith("C_"),
            -a["positions"],
            a["review_key"],
        )
    )
    write(out / "semantic.csv", rows, list(rows[0]))
    write(out / "semantic_queue.csv", queue, [*rows[0], "positions", "documents"])
    return {
        "cross": Counter(x["cross"] for x in rows),
        "U_matched": sum(x["status"] == "U" and x["matched"] > 0 for x in rows),
        "proposals": Counter(x["proposal"] for x in rows),
        "review_groups": len(queue),
        "linked_positions": sum(bool(x["register_sources"]) for x in rows),
    }
