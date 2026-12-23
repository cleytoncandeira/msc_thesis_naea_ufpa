"""Conservative candidate identities. Never adjudicate an NC or its closure."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date

from .companies import org_key
from .domain import norm
from .storage import write


def token(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def year_hint(text):
    years = set(re.findall(r"\b20\d\d\b", text))
    if len(years) != 1 or re.search(r"\d{3}/|/\d{3}\b", text):
        return ""
    year = years.pop()
    for day, month in re.findall(r"\b(\d{1,2})/(\d{1,2})\b", text):
        try:
            date(int(year), int(month), int(day))
        except ValueError:
            return ""
    return year


def farm_name(text):
    value = re.sub(r"^fazenda\s*(?:\d+\s*[:–-]|:)\s*", "", norm(text))
    value = re.sub(r"^fazenda\s+", "", value)
    if (
        not re.search("[a-z]", value)
        or re.search(
            r"[/,;:|&]|\b(?:e|fazendas|para|que|foram|nao|foi|de modo|possui)\b", value
        )
        or len(value) > 65
    ):
        return ""
    return value


def recover_farm(row):
    heading = row["farm_hint"]
    if heading:
        return heading, "heading" if farm_name(heading) else "review_heading"
    if row["scope_hint"] != "production":
        return "", "not_individual"
    text = row["finding"]
    if len(re.findall(r"\bfazendas?\b", text, re.IGNORECASE)) != 1:
        return "", "review"
    match = re.search(
        r"\bFazenda [A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-záéíóúâêôãõçü]{2,}(?=,| ainda | frequentam | desta forma | e desta )",
        text,
    )
    if match and not re.search(
        r"\b(?:outra|exceto|vizinha|terceira|fora da)\b", norm(text)
    ):
        return match[0], "finding_review"
    return "", "review"


def resolve(rows):
    groups = defaultdict(list)
    contexts = defaultdict(set)
    longitudinal = defaultdict(set)
    seen = set()
    for r in rows:
        if r["source"] != "table":
            continue
        uid = r["source_id"]
        if uid in seen:
            raise ValueError("Fonte duplicada")
        seen.add(uid)
        name = org_key(r["organization_hint"])
        company = (
            token("org", name)
            if name
            and r["identity_review"]
            in ("associacao_observada", "sem_codigo_padronizado")
            else ""
        )
        heading, method = recover_farm(r)
        r = {**r, "farm_hint": heading, "farm_method": method}
        farm = farm_name(heading)
        unit = token(company, farm) if company and farm else ""
        period = norm(r["date_hint"])
        year = year_hint(period)
        audit = (
            token(company, period, norm(r["certificate_hint"]))
            if company and year
            else ""
        )
        scope = r["scope_hint"]
        codes = " ".join(sorted(set(r["indicators"].split())))
        eligible = bool(
            unit and audit and codes and r["text_id"] and scope and scope != "unknown"
        )
        context = (
            token(farm, period, scope, codes, r["text_id"])
            if farm and year and codes and r["text_id"]
            else ""
        )
        if context and company:
            contexts[context].add(company)
        series = token(unit, scope, codes) if eligible else ""
        if series:
            longitudinal[series].add(year)
        fingerprint = (
            token(
                audit,
                unit,
                codes,
                scope,
                r["levels"],
                r["text_id"],
                norm(r["action_or_evidence"]),
            )
            if eligible and method != "finding_review"
            else token(uid)
        )
        groups[fingerprint].append((r, company, unit, audit, year, context, series))
    events = []
    bridge = []
    for fingerprint, items in sorted(groups.items()):
        clash = len({x[0]["document_id"] for x in items}) != len(items)
        for bucket in [[x] for x in items] if clash else [items]:
            r, company, unit, audit, year, context, series = bucket[0]
            event = token("nc", fingerprint, r["source_id"] if clash else "")
            years = sorted(longitudinal[series])
            events.append(
                {
                    "event_id": event,
                    "company_id": company,
                    "farm_id": unit,
                    "audit_id": audit,
                    "year_hint": year,
                    "organization_hint": r["organization_hint"],
                    "farm_hint": r["farm_hint"],
                    "farm_method": r["farm_method"],
                    "date_hint": r["date_hint"],
                    "certificate_hint": r["certificate_hint"],
                    "scope_hint": r["scope_hint"],
                    "indicators": r["indicators"],
                    "levels": r["levels"],
                    "finding": r["finding"],
                    "action_or_evidence": r["action_or_evidence"],
                    "source_count": len(bucket),
                    "resolution": "same_document_review"
                    if clash
                    else "duplicate_candidate"
                    if len(bucket) > 1
                    else "incomplete"
                    if not series
                    else "single_source",
                    "context_id": context,
                    "alternative_names": len(contexts[context]) > 1,
                    "series_id": series,
                    "series_years": " ".join(years),
                    "recurrence": "review_multiple_years"
                    if len(years) > 1
                    else "undetermined",
                    "closure": "undetermined",
                }
            )
            for source, *_ in bucket:
                bridge.append(
                    {
                        "event_id": event,
                        "source_id": source["source_id"],
                        "pdf": source["pdf"],
                        "page": source["page"],
                    }
                )
    if len(bridge) != len(seen):
        raise ValueError("Perda de fontes")
    return events, bridge


def export(folder, rows):
    events, bridge = resolve(rows)
    audit_sources(folder, rows, events, bridge)
    write(
        folder / "events.csv",
        events,
        [
            "event_id",
            "company_id",
            "farm_id",
            "audit_id",
            "year_hint",
            "organization_hint",
            "farm_hint",
            "farm_method",
            "date_hint",
            "certificate_hint",
            "scope_hint",
            "indicators",
            "levels",
            "finding",
            "action_or_evidence",
            "source_count",
            "resolution",
            "context_id",
            "alternative_names",
            "series_id",
            "series_years",
            "recurrence",
            "closure",
        ],
    )
    write(
        folder / "event_sources.csv", bridge, ["event_id", "source_id", "pdf", "page"]
    )
    groups = defaultdict(list)
    for e in events:
        if e["company_id"]:
            groups[e["company_id"]].append(e)
    summary = []
    for company, items in sorted(groups.items()):
        levels = Counter(e["levels"] for e in items)
        summary.append(
            {
                "company_id": company,
                "organization_hint": items[0]["organization_hint"],
                "table_rows": sum(e["source_count"] for e in items),
                "candidate_groups": len(items),
                "major": levels["maior"],
                "minor": levels["menor"],
                "other": len(items) - levels["maior"] - levels["menor"],
                "year_hints": " ".join(
                    sorted({e["year_hint"] for e in items if e["year_hint"]})
                ),
                "farm_keys": len({e["farm_id"] for e in items if e["farm_id"]}),
            }
        )
    write(
        folder / "company_candidates.csv",
        summary,
        [
            "company_id",
            "organization_hint",
            "table_rows",
            "candidate_groups",
            "major",
            "minor",
            "other",
            "year_hints",
            "farm_keys",
        ],
    )
    panel = defaultdict(list)
    for e in events:
        if (
            e["company_id"]
            and e["year_hint"]
            and e["indicators"]
            and e["scope_hint"] not in ("", "unknown")
        ):
            codes = " ".join(sorted(set(e["indicators"].split())))
            panel[e["company_id"], e["scope_hint"], codes].append(e)
    result = []
    for (company, scope, codes), items in sorted(panel.items()):
        years = sorted({x["year_hint"] for x in items})
        for year in years:
            subset = [x for x in items if x["year_hint"] == year]
            result.append(
                {
                    "company_id": company,
                    "organization_hint": items[0]["organization_hint"],
                    "scope_hint": scope,
                    "indicators": codes,
                    "year_hint": year,
                    "first_observed_year": years[0],
                    "last_observed_year": years[-1],
                    "observed_years": len(years),
                    "table_rows": sum(x["source_count"] for x in subset),
                    "candidate_groups": len(subset),
                    "missing_farm": sum(not x["farm_id"] for x in subset),
                }
            )
    write(
        folder / "organization_year.csv",
        result,
        [
            "company_id",
            "organization_hint",
            "scope_hint",
            "indicators",
            "year_hint",
            "first_observed_year",
            "last_observed_year",
            "observed_years",
            "table_rows",
            "candidate_groups",
            "missing_farm",
        ],
    )


def audit_sources(folder, rows, events, bridge):
    by_id = {x["event_id"]: x for x in events}
    mapped = {x["source_id"]: by_id[x["event_id"]] for x in bridge}
    pages = defaultdict(list)
    for r in rows:
        if (
            r["source"] == "table"
            and r["block_hint"]
            and r["scope_hint"] == "production"
        ):
            pages[r["document_id"], r["block_hint"], int(r["page"])].append(r)
    ledger = []
    for r in rows:
        if r["source"] != "table":
            continue
        e = mapped[r["source_id"]]
        before, method = recover_farm(r)
        nearby = []
        if r["scope_hint"] == "production" and not before and r["block_hint"]:
            for offset in (-1, 1):
                page = int(r["page"]) + offset
                group = pages.get((r["document_id"], r["block_hint"], page), [])
                for hint in sorted(
                    {x["farm_hint"] for x in group if farm_name(x["farm_hint"])}
                ):
                    nearby.append(f"p. {page} — {hint}")
        flags = []
        if not e["company_id"]:
            flags.append("organization")
        if not e["year_hint"]:
            flags.append("period")
        if r["scope_hint"] == "unknown":
            flags.append("scope")
        elif r["scope_hint"] == "production" and not farm_name(before):
            flags.append("farm")
        elif r["scope_hint"] in ("group", "custody"):
            flags.append("collective_scope")
        if method == "finding_review":
            flags.append("check_finding")
        if e["alternative_names"]:
            flags.append("alternative_names")
        ledger.append(
            {
                "source_id": r["source_id"],
                "event_id": e["event_id"],
                "pdf": r["pdf"],
                "page": r["page"],
                "scope": r["scope_hint"],
                "organization": r["organization_hint"],
                "date": r["date_hint"],
                "raw_heading": r["farm_hint"],
                "farm_candidate": before,
                "method": method,
                "adjacent_headings": " | ".join(nearby),
                "review_flags": " ".join(flags),
                "finding": r["finding"],
            }
        )
    write(
        folder / "identity_trace.csv",
        ledger,
        [
            "source_id",
            "event_id",
            "pdf",
            "page",
            "scope",
            "organization",
            "date",
            "raw_heading",
            "farm_candidate",
            "method",
            "adjacent_headings",
            "review_flags",
            "finding",
        ],
    )
