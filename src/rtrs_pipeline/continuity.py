"""Trace page breaks without treating a nearby site as a confirmed unit."""

import json
import re
from collections import defaultdict
from math import isfinite

from .domain import norm
from .event_identity import farm_name
from .storage import read, write


def columns(row):
    try:
        boxes = json.loads(row.get("source_boxes", "[]"))
        edges = [float(b[0]) for b in boxes] + [float(boxes[-1][2])]
        if (
            len(edges) >= 4
            and all(isfinite(x) for x in edges)
            and edges == sorted(set(edges))
        ):
            return edges
    except (TypeError, ValueError, IndexError, KeyError):
        pass
    return []


def order(row):
    return int(row.get("table", 0)), int(row.get("row", 0))


def check(previous, segment):
    if not previous:
        return "sem_pagina_anterior"
    first = segment[0]
    block = first["preceding_block_hint"]
    if not block or any(
        x["preceding_block_hint"] != block
        or x["scope_hint"] != "production"
        or x["pdf"] != previous["pdf"]
        or x["register_id"].rsplit(":", 3)[0]
        != previous["register_id"].rsplit(":", 3)[0]
        for x in [previous, *segment]
    ):
        return "mudanca_de_contexto"
    if int(first["page"]) != int(previous["page"]) + 1:
        return "pagina_descontinua"
    if not farm_name(previous["farm_heading_hint"]):
        return "sem_cabecalho_individual"
    if "table_edge" not in previous.get("flags", "").split() or order(first)[1] not in (
        1,
        2,
    ):
        return "quebra_nao_demonstrada"
    layout = columns(previous)
    if not layout:
        return "geometria_ausente"
    last = previous
    for row in segment:
        if row["farm_heading_hint"] or order(row)[0] != order(first)[0]:
            return "nova_secao"
        coords = columns(row)
        if len(coords) != len(layout) or any(
            abs(a - b) > 5 for a, b in zip(layout, coords, strict=True)
        ):
            return "geometria_divergente"
        if norm(row.get("section_hint", "")) != norm(previous.get("section_hint", "")):
            return "nova_secao"

        def number(x):
            return tuple(map(int, x["indicators"].split()[0].split(".")))

        if number(row) < number(last):
            return "reinicio_indicadores"
        last = row
    return "continuidade_candidata"


def export(folder, registers):
    trace = read(folder / "identity_trace.csv")
    byid = {x["source_id"]: x for x in trace}
    pages = defaultdict(list)
    for uid, row in registers.items():
        pages[uid.rsplit(":", 3)[0], int(row["page"])].append(row)
    for rows in pages.values():
        rows.sort(key=order)
    output = []
    for (doc, page), rows in sorted(pages.items()):
        prior = pages.get((doc, page - 1), [])
        prev = prior[-1] if prior else None
        for i, row in enumerate(rows):
            uid = row["register_id"]
            x = byid[uid]
            if not x["adjacent_headings"] and x["method"] != "finding_review":
                continue
            reason = check(prev, rows[: i + 1])
            suggestion = (
                prev["farm_heading_hint"] if reason == "continuidade_candidata" else ""
            )
            related = []
            if x["method"] == "finding_review":
                for other in prior + pages.get((doc, page + 1), []):
                    y = byid[other["register_id"]]
                    if (
                        y["method"] != "finding_review"
                        or other["preceding_block_hint"] != row["preceding_block_hint"]
                        or not row["preceding_block_hint"]
                    ):
                        continue
                    a, b = map(farm_name, (x["farm_candidate"], y["farm_candidate"]))
                    if (
                        a
                        and len(a) == len(b)
                        and sum(l != r for l, r in zip(a, b, strict=True)) == 1
                    ):
                        related.append(y["farm_candidate"])
                reason = "mencao_direta"
                suggestion = ""
            contractor = re.search(
                r"\b(?:empresa\s+)?terceirizada\s+([A-Z][A-Z0-9.-]{1,})\b", x["finding"]
            )
            if contractor:
                reason = "terceirizada_revisar"
                suggestion = ""
            elif related:
                reason = "grafia_proxima_revisar"
            output.append(
                {
                    "source_id": uid,
                    "event_id": x["event_id"],
                    "pdf": x["pdf"],
                    "page": page,
                    "indicators": row["indicators"],
                    "status": reason,
                    "candidate": suggestion or x["farm_candidate"],
                    "previous_source": prev["register_id"] if prev else "",
                    "similar_names": " | ".join(sorted(set(related))),
                    "contractor": contractor[1] if contractor else "",
                    "finding": x["finding"],
                }
            )
    write(
        folder / "continuity.csv",
        output,
        [
            "source_id",
            "event_id",
            "pdf",
            "page",
            "indicators",
            "status",
            "candidate",
            "previous_source",
            "similar_names",
            "contractor",
            "finding",
        ],
    )
    batches = defaultdict(list)
    for r in output:
        if r["status"] == "continuidade_candidata":
            batches[r["previous_source"]].append(r)
    todo = []
    for uid, batch in batches.items():
        first = batch[0]
        todo.append(
            {
                "pdf": first["pdf"],
                "previous_page": int(first["page"]) - 1,
                "page": first["page"],
                "candidate": first["candidate"],
                "records": len(batch),
                "previous_source": uid,
                "previous_finding": byid[uid]["finding"],
                "first_finding": first["finding"],
                "last_finding": batch[-1]["finding"],
                "indicators": " | ".join(x["indicators"] for x in batch),
            }
        )
    write(
        folder / "page_breaks.csv",
        sorted(todo, key=lambda r: -r["records"]),
        [
            "pdf",
            "previous_page",
            "page",
            "candidate",
            "records",
            "previous_source",
            "previous_finding",
            "first_finding",
            "last_finding",
            "indicators",
        ],
    )
