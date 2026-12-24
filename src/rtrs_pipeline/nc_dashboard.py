"""Render the local event explorer from reconciled tables."""

import json
from pathlib import Path

from .storage import read


def render(folder):
    events = read(folder / "events.csv")
    by_id = {x["event_id"]: x for x in events}
    if len(by_id) != len(events):
        raise ValueError("Identificador de evento repetido")
    for event in events:
        event["refs"] = []
    sources = {
        x["source_id"]: x
        for x in read(folder / "sources.csv")
        if x["source"] == "table"
    }
    traces = (
        {r["source_id"]: r for r in read(folder / "identity_trace.csv")}
        if (folder / "identity_trace.csv").exists()
        else {}
    )
    checks = (
        {r["source_id"]: r for r in read(folder / "continuity.csv")}
        if (folder / "continuity.csv").exists()
        else {}
    )
    for ref in read(folder / "event_sources.csv"):
        row = sources.pop(ref["source_id"])
        event = by_id[ref["event_id"]]
        trace = traces.get(ref["source_id"], {})
        info = checks.get(ref["source_id"], {})
        event.setdefault("continuity", info.get("status", ""))
        event.setdefault("proposed_site", info.get("candidate", ""))
        event.setdefault("similar_names", info.get("similar_names", ""))
        event.setdefault("contractor", info.get("contractor", ""))
        event.setdefault("adjacent", []).append(trace.get("adjacent_headings", ""))
        event["refs"].append(
            [
                row[k]
                for k in (
                    "pdf",
                    "page",
                    "source_id",
                    "finding",
                    "action_or_evidence",
                    "identity_review",
                    "block_hint",
                )
            ]
        )
    if sources or any(len(e["refs"]) != int(e["source_count"]) for e in events):
        raise ValueError("Fontes não reconciliadas")
    template = Path(__file__).with_name("nc_dashboard.html").read_text(encoding="utf8")
    payload = json.dumps(events, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    (folder / "Observatorio_NC_RTRS.html").write_text(
        template.replace("__EVENTS__", payload), encoding="utf8"
    )
