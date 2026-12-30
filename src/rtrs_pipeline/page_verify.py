"""Compare NC table candidates with immutable source pages."""

import base64
import hashlib
import html
import json
import re
from collections import defaultdict
from pathlib import Path

from .domain import norm
from .event_identity import farm_name
from .storage import read, write

try:  # compact() e locate() não precisam do PyMuPDF.
    import fitz
except ImportError:
    fitz = None


def locate(folder, required):
    if not required:
        return {}
    found = {}
    for p in sorted(folder.rglob("*")):
        if p.is_file() and p.suffix.lower() == ".pdf":
            with p.open("rb") as f:
                uid = "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()
            if uid in required:
                found[uid] = p
                if len(found) == len(required):
                    break
    return found


def compact(text):
    return re.sub("[^a-z0-9]", "", norm(text))


def inspect_row(page, pix, row):
    boxes = json.loads(row["source_boxes"])

    def cell(box):
        return compact(page.get_text("text", clip=fitz.Rect(box) + (-1, -1, 1, 1)))

    codes = re.findall(
        r"(?<![\d.])\d+(?:\.\d+){2,}(?!\.\d)",
        page.get_text("text", clip=fitz.Rect(boxes[0]) + (-1, -1, 1, 1)),
    )
    if not all(c in codes for c in row["indicators"].split()):
        return "codigo"
    text = compact(row["description"])
    if len(text) < 10 or text[:35] not in cell(boxes[-2]):
        return "texto"
    # Look for a dark vertical rule along both boundaries of the finding cell.
    x0, y0, x1, y1 = boxes[-2]
    if x0 < 0 or x1 > pix.width or y0 < 0 or y1 > pix.height:
        return "fora_da_pagina"
    for edge in (x0, x1):
        x = round(edge)
        samples = range(max(0, int(y0) + 2), min(pix.height, int(y1) - 2), 2)
        if len(samples) < 3 or sum(
            min(pix.pixel(i, y)[0] for i in range(max(0, x - 2), min(pix.width, x + 3)))
            < 200
            for y in samples
        ) < 0.65 * len(samples):
            return "borda"
    return ""


def markers(page, left):
    ys = []
    for block in page.get_text("dict", flags=0)["blocks"]:
        for line in block.get("lines", []):
            x, y, end, _ = line["bbox"]
            title = norm("".join(z["text"] for z in line["spans"]))
            if (
                abs(x - left) <= 26 or abs((x + end - page.rect.width) / 2) < 22
            ) and re.match(r"^(?:fazendas?|finca)\b", title):
                ys.append(y)
    return sorted(ys)


def conflicts(traces, farm):
    return sorted(
        {
            x["farm_candidate"]
            for x in traces
            if x["method"] == "finding_review"
            and farm_name(x["farm_candidate"]) != farm_name(farm)
        }
    )


def picture(page, rows):
    for row in rows:
        boxes = json.loads(row["source_boxes"])
        rect = fitz.Rect(boxes[0]) | fitz.Rect(boxes[-1])
        page.draw_rect(rect, color=(0.9, 0.25, 0.06), width=1.3)
    return base64.b64encode(
        page.get_pixmap(matrix=fitz.Matrix(1.35, 1.35)).tobytes("jpeg", jpg_quality=78)
    ).decode()


def verify(root, folder):
    out = root / "nc_history"
    regs = {
        r["register_id"]: r for r in read(root / "audit_registers/register_rows.csv")
    }
    groups = defaultdict(list)
    for r in read(out / "continuity.csv"):
        if r["status"] == "continuidade_candidata":
            groups[r["previous_source"]].append(r["source_id"])
    trace = read(out / "identity_trace.csv")
    docs = {k.rsplit(":", 3)[0] for k in groups}
    paths = locate(Path(folder), docs)
    results = []
    gallery = []
    for k, ids in groups.items():
        uid = k.rsplit(":", 3)[0]
        prev = regs[k]
        n = int(prev["page"])
        rows = [regs[i] for i in ids]
        farm = prev["farm_heading_hint"]
        reasons = []
        last = tuple(int(rows[-1][k]) for k in ("table", "row"))
        segment = [
            t
            for t in trace
            if t["source_id"].rsplit(":", 3)[0] == uid
            and int(t["page"]) == n + 1
            and tuple(int(regs[t["source_id"]][k]) for k in ("table", "row")) <= last
        ]
        other = conflicts(segment, farm)
        if other:
            reasons.append("nome_divergente")
        images = ""
        if uid not in paths:
            reasons.append("arquivo_ausente_ou_divergente")
        else:
            with fitz.open(paths[uid]) as doc:
                p, q = doc[n - 1], doc[n]
                if p.rotation or q.rotation:
                    reasons.append("rotacao")
                else:
                    a = json.loads(prev["source_boxes"])[0]
                    b = json.loads(rows[-1]["source_boxes"])[0]
                    headers = [y for y in markers(p, a[0]) if y < a[1]]
                    if not headers or compact(farm) not in compact(
                        p.get_text(
                            "text",
                            clip=fitz.Rect(
                                0,
                                headers[-1] - 2,
                                p.rect.width,
                                min(a[1] + 1, headers[-1] + 42),
                            ),
                        )
                    ):
                        reasons.append("cabecalho")
                    if any(y >= a[3] - 2 for y in markers(p, a[0])) or any(
                        y < b[3] - 2 for y in markers(q, b[0])
                    ):
                        reasons.append("nova_unidade")
                    for page, items in [(p, [prev]), (q, rows)]:
                        pix = page.get_pixmap(colorspace=fitz.csGRAY)
                        for item in items:
                            reason = inspect_row(page, pix, item)
                            if reason:
                                reasons.append(reason)
                images = "".join(
                    '<img loading="lazy" src="data:image/jpeg;base64,' + img + '">'
                    for img in [picture(p, [prev]), picture(q, rows)]
                )
        status = "revisar" if reasons else "suporte_geometrico"
        why = " ".join(sorted(set(reasons)))
        title = f"{prev['pdf']} · pp. {n}–{n + 1} · {farm} · {len(ids)} linha(s) · {why or 'suporte geométrico'}"
        if other:
            title += " · " + ", ".join(other)
        gallery.append(
            (
                bool(reasons),
                f"<details><summary>{html.escape(title)}</summary><div>{images}</div></details>",
            )
        )
        for i in ids:
            results.append(
                {
                    "source_id": i,
                    "previous_source": k,
                    "pdf": prev["pdf"],
                    "page": n + 1,
                    "candidate": farm,
                    "status": status,
                    "flags": why,
                    "other_names": " | ".join(other),
                    "hash_match": uid in paths,
                }
            )
    write(
        out / "page_checks.csv",
        results,
        [
            "source_id",
            "previous_source",
            "pdf",
            "page",
            "candidate",
            "status",
            "flags",
            "other_names",
            "hash_match",
        ],
    )
    body = "".join(x for _, x in sorted(gallery, reverse=True))
    (out / "Conferencia_RTRS.html").write_text(
        f"""<!doctype html><html lang="pt-BR"><meta charset=utf-8><title>Conferência RTRS</title><style>body{{background:#faf9f5;color:#153e33;font:16px system-ui;margin:3%}}summary{{cursor:pointer;padding:12px;border-bottom:1px solid #ccd6ce}}details[open] summary{{background:#123c32;color:white;position:sticky;top:0}}div{{display:flex;overflow:auto}}img{{width:max(620px,46vw);display:block;cursor:zoom-in}}img.big{{width:980px;cursor:zoom-out}}</style><h1>Continuidade das tabelas RTRS</h1><p>{len(paths)} de {len(docs)} PDFs conferidos por hash · {len(groups)} pares de páginas · {len(results)} registros</p><p>Abra cada linha para comparar a página anterior com a seguinte. O contorno laranja identifica as linhas examinadas. Clique na imagem para ampliar. Suporte geométrico não confirma a identidade da fazenda.</p>{body}<script>document.onclick=e=>{{if(e.target.tagName==='IMG'){{e.preventDefault();e.target.classList.toggle('big')}}}}</script></html>""",
        encoding="utf8",
    )
    return results
