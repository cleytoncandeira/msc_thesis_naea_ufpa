"""Consolidação exploratória de critérios. Não modifica decisões."""

import hashlib
import re
from collections import Counter, defaultdict
from datetime import date

from .domain import codes, norm
from .storage import read, write


def period(raw):
    s = norm(raw)
    years = set(re.findall(r"\b20\d\d\b", s))
    if len(years) != 1:
        return ""
    try:
        stamps = [
            date(int(y), int(m), int(d))
            for d, m, y in re.findall(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b", s)
        ]
        if stamps != sorted(stamps):
            return ""
        for first, last, m, y in re.findall(
            r"(?<![\d/])(\d{1,2}) (?:a|ate|e) (\d{1,2})/(\d{1,2})/(20\d\d)\b", s
        ):
            if int(first) > int(last):
                return ""
            date(int(y), int(m), int(first))
    except ValueError:
        return ""
    return next(iter(years))


def reconcile(rows):
    labels = {x["status"] for x in rows}
    if len(labels) != 1:
        return "U", "divergencia"
    value = next(iter(labels))
    if value == "C" and any(x["register_sources"] for x in rows):
        return "U", "revisar_historico"
    return value, "unico" if len(rows) == 1 else "concordante"


def summarize(values):
    n = Counter(values)
    applicable = n.total() - n["NA"]
    balance = n["C"] - n["NC"] - n["SE"]
    return {
        **{s: n[s] for s in ["C", "NC", "SE", "U", "NA"]},
        "positions": n.total(),
        "partial": balance if applicable > n["U"] else "",
        "min_points": balance - n["U"] if applicable else "",
        "max_points": balance + n["U"] if applicable else "",
        "min_pct": round(100 * n["C"] / applicable, 2) if applicable else "",
        "max_pct": round(100 * (n["C"] + n["U"]) / applicable, 2) if applicable else "",
    }


def build(root, history):
    out = root / "full_review"
    profiles = {x["block_id"]: x for x in read(root / "profiles.csv")}
    groups = defaultdict(list)
    mapping = []
    for x in read(out / "versions.csv"):
        b = x["block_id"]
        p = profiles[b]
        yr = period(p["date_raw"])
        reason = (
            x["route"]
            if x["route"] != "screen"
            else "identidade"
            if not p["org_key"]
            or p["review"] not in {"sem_codigo_padronizado", "associacao_observada"}
            else "data"
            if not yr
            else "incluido"
        )
        key = (
            p["org_key"],
            p["cert_key"],
            p["review"],
            x["version"],
            yr,
            norm(p["date_raw"]),
        )
        unit = (
            hashlib.sha256(repr(key).encode()).hexdigest()
            if reason == "incluido"
            else ""
        )
        if unit:
            groups[unit].append(b)
        mapping.append(
            {
                "block_id": b,
                "pdf": x["pdf"],
                "unit": unit,
                "reason": reason,
                "name": p["organization_candidate"],
                "review": p["review"],
                "version": x["version"],
                "date": p["date_raw"],
                "year": yr,
            }
        )

    def dated(r):
        return profiles[r["block_id"]]["org_key"], norm(r["date"]), r["version"]

    coded = {
        dated(r) for r in mapping if r["unit"] and profiles[r["block_id"]]["cert_key"]
    }
    for r in mapping:
        if r["unit"] and not profiles[r["block_id"]]["cert_key"] and dated(r) in coded:
            groups.pop(r["unit"], None)
            r.update(reason="possivel_repeticao_sem_codigo", unit="")
    entries = defaultdict(dict)
    for x in read(out / "semantic.csv"):
        entries[x["block_id"]][x["criterion_id"]] = x
    by_source = {
        x["source_id"]: x["event_id"] for x in read(history / "event_sources.csv")
    }
    events = {x["event_id"]: x for x in read(history / "events.csv")}
    links = defaultdict(set)
    for r in read(history / "sources.csv"):
        if (
            r["source"] == "table"
            and r["scope_hint"] == "production"
            and r["block_hint"]
        ):
            links[r["block_hint"]].add(by_source[r["source_id"]])
    units = []
    positions = []
    by_org = defaultdict(list)
    by_code = defaultdict(list)
    by_unit = {}
    for unit, ids in sorted(groups.items()):
        p = profiles[ids[0]]
        version = entries[ids[0]]["1.1"]["version"]
        base = {
            "name": p["organization_candidate"],
            "org_key": p["org_key"],
            "certificate": p["cert_key"],
            "review": p["review"],
            "version": version,
        }
        key = tuple(base[k] for k in ("org_key", "certificate", "review", "version"))
        values = []
        for code in codes:
            rows = [entries[b][code] for b in ids]
            value, control = reconcile(rows)
            values.append(value)
            by_code[version, code].append(value)
            positions.append(
                {
                    "unit": unit,
                    **base,
                    "date": p["date_raw"],
                    "criterion": code,
                    "status": value,
                    "control": control,
                    "source_labels": "|".join(x["status"] for x in rows),
                    "blocks": "|".join(ids),
                    "evidence_ids": "|".join(x["evidence_id"] for x in rows),
                    "table_link": int(any(x["register_sources"] for x in rows)),
                }
            )
        event_ids = set().union(*(links[b] for b in ids))
        by_unit[unit] = event_ids
        by_org[key].append((unit, base, values))
        units.append(
            {
                "unit": unit,
                **base,
                "year": period(p["date_raw"]),
                "date": p["date_raw"],
                "blocks": len(ids),
                "pdfs": " | ".join(sorted({profiles[b]["pdf"] for b in ids})),
                **summarize(values),
                "candidate_events": len(event_ids),
            }
        )
    orgs = []
    for group in by_org.values():
        event_ids = set().union(*(by_unit[u] for u, _, _ in group))
        counts = Counter(events[e]["levels"] for e in event_ids)
        orgs.append(
            {
                **group[0][1],
                "units": len(group),
                **summarize(v for _, _, vals in group for v in vals),
                "candidate_events": len(event_ids),
                "major": counts["maior"],
                "minor": counts["menor"],
                "other": len(event_ids) - counts["maior"] - counts["menor"],
                "incomplete": sum(
                    events[e]["resolution"] == "incomplete" for e in event_ids
                ),
                "event_ids": "|".join(sorted(event_ids)),
            }
        )
    event_groups = defaultdict(set)
    for u in units:
        for e in by_unit[u["unit"]]:
            for code in set(events[e]["indicators"].split()):
                if re.fullmatch(r"[1-5]\.\d+\.\d+", code):
                    event_groups[u["version"], code].add(e)
    nc_summary = []
    for (v, code), ids in sorted(event_groups.items()):
        levels = Counter(events[e]["levels"] for e in ids)
        nc_summary.append(
            {
                "version": v,
                "indicator": code,
                "candidate_events": len(ids),
                "major": levels["maior"],
                "minor": levels["menor"],
                "other": len(ids) - levels["maior"] - levels["menor"],
                "incomplete": sum(events[e]["resolution"] == "incomplete" for e in ids),
                "event_ids": "|".join(sorted(ids)),
            }
        )
    nc_summary.sort(key=lambda r: -r["candidate_events"])
    criteria = [
        {"version": v, "criterion": k, **summarize(vals)}
        for (v, k), vals in sorted(by_code.items())
    ]
    if len(positions) != len(units) * 28 or sum(x["positions"] for x in orgs) != len(
        positions
    ):
        raise ValueError("Totais divergentes")
    for name, rows in [
        ("production_nc", nc_summary),
        ("unit_map", mapping),
        ("unit_criteria", positions),
        ("units", units),
        ("organization_bounds", orgs),
        ("criterion_bounds", criteria),
    ]:
        write(out / (name + ".csv"), rows, list(rows[0]) if rows else ["version"])
    return {
        "routes": Counter(x["reason"] for x in mapping),
        "units": len(units),
        "names": len({x["org_key"] for x in orgs}),
        "profiles": len(orgs),
        "controls": Counter(x["control"] for x in positions),
        "unique_candidate_events": len(set().union(*by_unit.values())),
        **summarize(x["status"] for x in positions),
    }
