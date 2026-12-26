"""Documentary recurrence candidates. Never infer persistence from silence."""

import re
from collections import Counter, defaultdict

import fitz

from .domain import norm
from .event_identity import token, year_hint
from .link_review import site_key
from .page_verify import locate
from .storage import read, write


def action(text):
    t = norm(text).strip(" .-")
    if t in {"", "n/a", "na", "–"}:
        return "sem_descricao"
    if re.search(
        r"\b(?:insatisfatori|nao foram apresentadas acoes corretivas satisfatorias|nao satisfatori)",
        t,
    ):
        return "insatisfatoria"
    if re.search(
        r"\b(?:nenhuma acao corretiva apresentada|nao foram apresentadas tratativas|nao foi apresentada acao corretiva)\b",
        t,
    ):
        return "nao_apresentada"
    if re.match(
        r"(?:acao corretiva: *)?(?:aberta solicitacao|sera |serao |previst|solicitad|programad)",
        t,
    ):
        return "solicitacao_ou_plano"
    if re.match(
        r"(?:(?:acao corretiva|correcao): *|foi |foram )*(?:realizad|implantad|implementad|instalad|construid|criad|disponibilizad|incluid|corrigid|providenciad|elaborad|apresentad)",
        t,
    ):
        return "acao_ou_entrega_relatada"
    return "outro_texto"


def notices(text):
    s = " ".join(text.split())
    for m in re.finditer(
        r"\b(?:NC|n[aã]o[ -]conformidade)\s+(?:(?:foi|est[aá]|permanece|ainda|n[aã]o)\s+){0,3}(?:encerrada|fechada|sanada|em aberto|resolvida)\b",
        s,
        re.IGNORECASE,
    ):
        left = s[max(0, m.start() - 360) : m.start()]
        if re.search(r"\b(?:se|nenhuma|sem|nao|uma hipotetica)\s*$", norm(left)):
            continue
        codes = re.findall(r"(?<![\d.])[1-5]\.\d+\.\d+(?!\d|\.\d)", left)
        status = (
            "revisar"
            if "?" in s[m.end() : m.end() + 2]
            else "abertura_ou_negacao"
            if re.search(
                r"\bem aberto|\bnao (?:foi |esta )?(?:encerrada|fechada|sanada|resolvida)",
                norm(m[0]),
            )
            else "encerramento_relatado"
        )
        yield {
            "mention": m[0],
            "status": status,
            "nearest": codes[-1] if codes else "",
            "context": left + m[0],
            "wording": token(norm(left[-155:]), norm(m[0])),
        }


def repeated(items):
    groups = defaultdict(list)
    for x in items:
        for code in set(x["indicators"].split()):
            if (
                not re.fullmatch(r"[1-5]\.\d+\.\d+", code)
                or not x["year"]
                or not x["org_key"]
            ):
                continue
            for level, unit in (("organizacao", ""), ("fazenda", x["site"])):
                if level == "fazenda" and not unit:
                    continue
                groups[level, x["org_key"], unit, x["version"], code].append(x)
    rows = []
    for (level, org, site, v, i), g in sorted(groups.items()):
        years = sorted({r["year"] for r in g})
        if len(years) < 2:
            continue
        cert = {x["certificate"] for x in g}
        status = (
            "mesmo_codigo"
            if len(cert) == 1 and "" not in cert
            else "sem_codigo"
            if cert == {""}
            else "codigos_distintos_ou_ausentes"
        )
        texts = defaultdict(set)
        for x in g:
            if x["finding"].strip():
                texts[norm(x["finding"])].add(x["year"])
        phrases = defaultdict(list)
        for x in g:
            phrases[x["year"], norm(x["finding"])].append(x)
        echo = any(len(y) > 1 for y in texts.values())
        rows.append(
            {
                "level": level,
                "name": g[0]["name"],
                "site": site,
                "version": v,
                "indicator": i,
                "years": " | ".join(years),
                "certificate_link": status,
                "certificates": " | ".join(sorted(cert)),
                "events": len(g),
                "stable_certificate": "sim"
                if any(
                    len({x["year"] for x in g if x["certificate"] == c}) > 1
                    for c in cert
                    if c
                )
                else "nao",
                "year_texts": len(phrases),
                "timeline": " | ".join(
                    f"{y} — {group[0]['finding']} ["
                    + " | ".join(
                        sorted(
                            {src for r in group for src in r["sources"].split(" | ")}
                        )
                    )
                    + "]"
                    for (y, _), group in sorted(phrases.items())
                ),
                "same_text": "sim" if echo else "nao",
                "event_ids": "|".join(sorted(x["event_id"] for x in g)),
            }
        )
    return rows


def build(root, history, originals):
    out = root / "full_review"
    selected = {
        e
        for r in read(out / "organization_bounds.csv")
        for e in r["event_ids"].split("|")
        if e
    }
    units = {r["unit"]: r for r in read(out / "units.csv")}
    blocks = {r["block_id"]: r["unit"] for r in read(out / "unit_map.csv") if r["unit"]}
    sources = {
        r["source_id"]: r
        for r in read(history / "sources.csv")
        if r["source"] == "table"
    }
    refs = defaultdict(set)
    source_units = defaultdict(set)
    for t in read(history / "event_sources.csv"):
        e = t["event_id"]
        s = sources[t["source_id"]]
        refs[e].add(f"{t['pdf']} p. {t['page']}")
        if s["block_hint"] in blocks:
            source_units[e].add(blocks[s["block_hint"]])
    allrows = []
    items = []
    for x in read(history / "events.csv"):
        e = x["event_id"]
        if not refs[e]:
            raise ValueError("Evento sem origem")
        candidates = source_units[e]
        u = units[next(iter(candidates))] if len(candidates) == 1 else {}
        site = (
            site_key(x["farm_hint"])
            if x["farm_id"] and x["farm_method"] == "heading"
            else ""
        )
        year = x["year_hint"] if u.get("year") == x["year_hint"] else ""
        row = {
            "event_id": e,
            "candidate_year": "",
            "candidate_site": "",
            "proposal_route": "",
            "subset": "recorte" if e in selected else "fora",
            "scope": x["scope_hint"],
            "name": x["organization_hint"],
            "org_key": u.get("org_key", ""),
            "certificate": u.get("certificate", ""),
            "version": u.get("version", ""),
            "year": year,
            "date": x["date_hint"],
            "site": site,
            "indicators": x["indicators"],
            "severity": x["levels"],
            "action": action(x["action_or_evidence"]),
            "finding": x["finding"],
            "response": x["action_or_evidence"],
            "resolution": x["resolution"],
            "sources": " | ".join(sorted(refs[e])),
        }
        allrows.append(row)
        if e in selected:
            items.append(row)
    if len(items) != len(selected) or len(allrows) != len(refs):
        raise ValueError("Eventos divergentes")
    proposals = {r["event_id"]: r for r in read(out / "event_review.csv")}
    alternative = []
    for r in items:
        a = proposals.get(r["event_id"], {})
        alt = r.copy()
        if a.get("route") in {"continuidade", "data_capa", "texto_correspondente"}:
            alt["site"] = site_key(a["farm"]) or r["site"]
        if (
            a.get("date_candidate")
            and not r["year"]
            and len(source_units[r["event_id"]]) == 1
        ):
            candidate = year_hint(a["date_candidate"])
            if candidate == units[next(iter(source_units[r["event_id"]]))]["year"]:
                alt["year"] = candidate
        r.update(
            candidate_year=alt["year"],
            candidate_site=alt["site"],
            proposal_route=a.get("route", ""),
        )
        alternative.append(alt)
    series = repeated(items)
    scenario = repeated(alternative)
    for row in series:
        row["scenario"] = "base"
    for row in scenario:
        row["scenario"] = "propostas"

    docs = {r["document_id"]: r for r in read(out / "documents.csv")}
    paths = locate(originals, set(docs))
    if set(paths) != set(docs):
        raise ValueError("Acervo incompleto")
    mentions = []
    pages = 0
    for uid, info in docs.items():
        with fitz.open(paths[uid]) as doc:
            for page in doc:
                pages += 1
                for m in notices(page.get_text()):
                    mentions.append({"pdf": info["pdf"], "page": page.number + 1, **m})
    if pages != sum(int(x["pages"]) for x in docs.values()):
        raise ValueError("Páginas divergentes")
    for name, rows in [
        ("action_history", allrows),
        ("repeat_candidates", series + scenario),
        ("closure_mentions", mentions),
    ]:
        write(out / (name + ".csv"), rows, list(rows[0]) if rows else ["event_id"])
    return {
        "inventory": len(allrows),
        "selected": len(items),
        "dated": sum(bool(r["year"]) for r in items),
        "with_site": sum(bool(r["site"]) for r in items),
        "actions": Counter(x["action"] for x in items),
        "alternative_series": Counter(r["level"] for r in scenario),
        "alternative_dated": sum(bool(r["year"]) for r in alternative),
        "alternative_sites": sum(bool(r["site"]) for r in alternative),
        "series": Counter(r["level"] for r in series),
        "pages": pages,
        "mentions": Counter(x["status"] for x in mentions),
        "distinct_wordings": len({m["wording"] for m in mentions}),
    }
