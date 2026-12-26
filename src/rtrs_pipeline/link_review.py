"""Reconcile incomplete event references without changing source identities."""

import re
from collections import Counter, defaultdict

import fitz

from .domain import norm
from .event_identity import farm_name, token, year_hint
from .page_verify import compact, locate
from .storage import read, write


def candidate_date(raw, org, cover):
    clean = norm(raw)
    if year_hint(clean) or not clean:
        return ""
    name = compact(re.sub(r"^grupo ", "", norm(org)))
    if len(name) < 8 or name not in compact(cover):
        return ""
    fixes = set()
    for m in re.finditer(r"(?<!\d)\d{3}(?!\d)", clean):
        a, b = m.span()
        if clean[b : b + 1] == "/":
            fixes.update(clean[:j] + clean[j + 1 :] for j in range(a, b))
        elif a and clean[a - 1] == "/":
            for y in set(re.findall(r"\b20\d{2}\b", clean)):
                if any(y[:j] + y[j + 1 :] == m[0] for j in range(4)):
                    fixes.add(clean[:a] + y + clean[b:])
    valid = set()
    for line in cover.splitlines():
        t = norm(line)
        folded = re.sub(r"(\d{2})/(\d{2}) a (\d{2})/\2/", r"\1 a \3/\2/", t)
        if folded in fixes and year_hint(folded):
            valid.add(line.strip())
    return next(iter(valid)) if len(valid) == 1 else ""


def site_key(name):
    return farm_name(re.sub(r"^fazenda\s*\d+\s+", "Fazenda ", norm(name)))


def signature(e):
    return token(
        e["company_id"],
        norm(e["certificate_hint"]),
        norm(e["date_hint"]),
        e["scope_hint"],
        " ".join(sorted(e["indicators"].split())),
        e["levels"],
        norm(e["finding"]),
        norm(e["action_or_evidence"]),
    )


def build(root, history, originals):
    out = root / "full_review"
    target = {
        i
        for r in read(out / "organization_bounds.csv")
        for i in r["event_ids"].split("|")
        if i
    }
    events = {
        r["event_id"]: r
        for r in read(history / "events.csv")
        if r["event_id"] in target
    }
    traces = defaultdict(list)
    for t in read(out / "identity_coverage.csv"):
        if t["event_id"] in events:
            traces[t["event_id"]].append(t)
    profiles = {x["block_id"]: x for x in read(root / "profiles.csv")}
    versions = {x["block_id"]: x for x in read(out / "versions.csv")}
    excluded = [x for x in read(out / "unit_map.csv") if x["reason"] == "identidade"]
    need = {x["block_id"].split("#")[0] for x in excluded}
    need.update(
        t["source_id"].rsplit(":", 3)[0]
        for k, ts in traces.items()
        if not events[k]["audit_id"]
        for t in ts
    )
    paths = locate(originals, need)
    if set(paths) != need:
        raise ValueError("Originais insuficientes")
    covers = {}
    proof = defaultdict(list)
    for uid, path in paths.items():
        with fitz.open(path) as doc:
            covers[uid] = doc[0].get_text()
            for x in excluded:
                b = x["block_id"]
                if b.split("#")[0] != uid:
                    continue
                r = profiles[b]
                v = versions[b]
                name = compact(r["organization_candidate"])
                code = compact(r["cert_key"])
                if len(name) < 8 or not code:
                    continue
                for j in range(int(v["start"]) - 1, int(v["end"])):
                    page = compact(doc[j].get_text())
                    if name in page and re.search(re.escape(code) + r"(?![0-9])", page):
                        proof[b].append(str(j + 1))
    for x in excluded:
        b = x["block_id"]
        x.update(
            certificate=profiles[b]["cert_key"],
            pages=" ".join(proof[b]),
            support="nome_codigo_mesma_pagina" if proof[b] else "revisar",
        )
    date_proof = defaultdict(set)
    sites = defaultdict(set)
    for k, e in events.items():
        if not e["company_id"]:
            continue
        sig = signature(e)
        for t in traces[k]:
            if not e["audit_id"]:
                cover = covers[t["source_id"].rsplit(":", 3)[0]]
                dt = candidate_date(e["date_hint"], e["organization_hint"], cover)
                if dt:
                    date_proof[sig].add((dt, t["pdf"]))
            if t["route"] in ("cabecalho", "geometria") and site_key(t["proposal"]):
                sites[sig].add(site_key(t["proposal"]))
    rows = []
    for k, e in events.items():
        if e["resolution"] != "incomplete":
            continue
        (t,) = traces[k]
        sig = signature(e)
        dates = date_proof[sig]
        dt = next(iter(dates))[0] if len({z[0] for z in dates}) == 1 else ""
        site = t["proposal"] if t["route"] in ("cabecalho", "geometria") else ""
        status = "sem_unidade"
        if len(sites[sig]) > 1 or t["route"] == "revisar_pagina":
            status = "conflito"
        elif not e["audit_id"] and not dt:
            status = "data_pendente"
        elif site_key(site):
            status = "data_capa" if dt else "continuidade"
        elif t["method"] == "review_heading":
            status = (
                "conjunto"
                if re.search(r" e |/|,", norm(t["raw_heading"]))
                else "cabecalho_invalido"
            )
        elif (
            len(sites[sig]) == 1
            and len(e["finding"]) >= 40
            and e["action_or_evidence"].strip()
        ):
            site = next(iter(sites[sig]))
            status = "texto_correspondente"
        rows.append(
            {
                "event_id": k,
                "pdf": t["pdf"],
                "page": t["page"],
                "organization": e["organization_hint"],
                "date": e["date_hint"],
                "date_candidate": dt,
                "cover_pdf": " | ".join(sorted(f for _, f in dates)),
                "farm": site or t["raw_heading"],
                "route": status,
                "indicator": e["indicators"],
                "finding": e["finding"],
                "signature": sig,
            }
        )
    write(out / "event_review.csv", rows, list(rows[0]) if rows else ["event_id"])
    write(
        out / "identity_exclusions.csv",
        excluded,
        list(excluded[0]) if excluded else ["block_id"],
    )
    return {
        "events": Counter(x["route"] for x in rows),
        "excluded": Counter(x["support"] for x in excluded),
    }
