"""RTRS evidence-first extraction: words, geometry, tables, text and candidates."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import fitz

VERSION = "2.0.4"
CRITERIA = {
    f"{p}.{c}"
    for p, total in ((1, 3), (2, 5), (3, 4), (4, 5), (5, 11))
    for c in range(1, total + 1)
}
CRITERION = re.compile(
    r"^\s*(?:crit[eé]rio\s+|criterion\s+|indicador\s+|indicator\s+)?([1-5]\.\d{1,2})(?:\.(\d{1,2}))?(?![\d.])(?:\s|[.:;\-–]|$)",
    re.I,
)
DASHES = str.maketrans("‐‑‒–—−", "------")
DATE = re.compile(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})(?!\d)")
ISO_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
CERT = re.compile(
    r"\b(?:RTRS[\s\-/]*[A-Z0-9][A-Z0-9/ .\-]{1,60}|FCID\s+RTRS\s+\d+(?:\s+\d+)?)", re.I
)
ALIASES = {
    "enterprise_name": [
        "nome da organizacao",
        "nome da organizacao certificada",
        "nome da fazenda / grupo",
        "nome da fazenda",
        "nome do produtor",
        "certified organization name",
        "producer name",
        "farm / group name",
        "client name",
        "name of the organization",
    ],
    "certificate_code": [
        "codigo do certificado",
        "numero do certificado",
        "n certificado",
        "n0 certificado",
        "no certificado",
        "nº certificado",
        "n° certificado",
        "certificate number",
        "certificate code",
        "certificate’s number",
        "certificate's number",
    ],
    "client_reference": ["cb's client number", "cb’s client number"],
    "certificate_validity_raw": ["validade do certificado", "certificate validity"],
    "issue_date": [
        "data de emissao",
        "data de emissao do ciclo",
        "certificate start date",
        "issue date",
        "date of issue",
    ],
    "expiration_date": [
        "data de validade",
        "data de vencimento",
        "certificate end date",
        "expiration date",
        "expiry date",
        "valid until",
    ],
    "audit_date_raw": [
        "datas de auditoria",
        "data da auditoria",
        "data de auditoria",
        "audit dates",
        "audit date",
        "dates of audit",
        "data da avaliacao",
    ],
    "enterprise_type": [
        "tipo de avaliacao",
        "tipo de certificado",
        "tipo de certificacao",
        "certificate type",
        "assessment type",
        "certification type",
    ],
    "member_count": [
        "numero de membros do grupo ou multi-site",
        "numero total de membros",
        "numero de membros",
        "number of members",
        "number of group members",
    ],
    "total_area_ha": [
        "area total (ha)",
        "area total da fazenda (ha)",
        "area total da fazenda/grupo (ha)",
        "total farm area (ha)",
        "total area (ha)",
    ],
    "cultivated_area_ha": [
        "area cultivada (ha)",
        "area plantada (ha)",
        "cultivated area (ha)",
        "planted area (ha)",
    ],
    "certified_soy_area_ha": [
        "area de soja a ser certificada (ha)",
        "area certificada de soja (ha)",
        "area certificada de soja",
        "soy certified area (ha)",
        "certified soy area (ha)",
    ],
    "certified_corn_area_ha": [
        "area certificada de milho (ha)",
        "area de milho a ser certificada (ha)",
        "certified corn area (ha)",
        "certified maize area (ha)",
    ],
    "cultivated_soy_area_ha": [
        "area cultivada de soja (ha)",
        "area plantada de soja (ha)",
        "soy planted area (ha)",
    ],
    "cultivated_corn_area_ha": [
        "area cultivada de milho (ha)",
        "area plantada de milho (ha)",
        "corn planted area (ha)",
    ],
    "certified_area_ha": ["area certificada (ha)", "certified area (ha)"],
    "actual_production_tonnes": [
        "producao real (toneladas)",
        "producao (toneladas) soja gmo real",
        "actual production (tonnes)",
        "actual production (tons)",
    ],
    "estimated_production_tonnes": [
        "producao estimada (toneladas)",
        "estimated production (tonnes)",
        "estimated production (tons)",
    ],
    "certified_soy_production_tonnes": [
        "producao de soja a ser certificada (ton)",
        "producao de soja a ser certificada (t)",
        "certified soy production (tonnes)",
    ],
    "certified_corn_production_tonnes": [
        "producao de milho a ser certificada (ton)",
        "certified corn production (tonnes)",
    ],
    "auditor": ["organismo de certificacao", "certification body", "empresa auditora"],
    "standard_version_raw": [
        "padroes rtrs utilizados para a avaliacao",
        "standard version",
        "versao do padrao",
    ],
}
NUM_FIELDS = {f for f in ALIASES if f.endswith("_ha") or f.endswith("_tonnes")} | {
    "member_count"
}
REQUIRED = ("enterprise_name", "certificate_code", "audit_date_raw")


def now():
    return datetime.now(timezone.utc).isoformat()


def norm(s):
    s = str(s or "").translate(DASHES).casefold()
    s = "".join(
        c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)
    )
    return re.sub(r"\s+", " ", s).strip(" :\t")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def dump_atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def rect_list(r):
    return [round(float(v), 3) for v in r]


def box_union(boxes):
    if not boxes:
        return None
    return [
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    ]


def display_box(page, box):
    r = fitz.Rect(box) * page.rotation_matrix
    return rect_list(r & page.rect)


def normalized_box(box, w, h):
    return [round(min(1, max(0, v / d)), 6) for v, d in zip(box, (w, h, w, h))]


def overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )


def area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def token(text, box, source, group, w, h, conf=None):
    return {
        "text": str(text),
        "bbox_pt": box,
        "bbox_norm": normalized_box(box, w, h),
        "source": source,
        "line_group": str(group),
        "ocr_confidence_raw": conf,
        "selected": True,
    }


def native_tokens(p):
    w, h = p.rect.width, p.rect.height
    return [
        token(t, display_box(p, (x0, y0, x1, y1)), "native", f"{b}:{l}", w, h)
        for x0, y0, x1, y1, t, b, l, n in p.get_text("words")
        if t.strip()
    ]


def logical_lines(words):
    # Row-wise reconstruction; preserves cells via x gaps, including mixed OCR.
    rows = []
    for t in sorted(
        (t for t in words if t["selected"]),
        key=lambda t: ((t["bbox_pt"][1] + t["bbox_pt"][3]) / 2, t["bbox_pt"][0]),
    ):
        b = t["bbox_pt"]
        center = (b[1] + b[3]) / 2
        height = max(1, b[3] - b[1])
        if rows and abs(center - rows[-1]["y"]) <= max(
            2.5, min(height, rows[-1]["h"]) * 0.48
        ):
            rows[-1]["tokens"].append(t)
        else:
            rows.append({"y": center, "h": height, "tokens": [t]})
    result = []
    for row in rows:
        ts = sorted(row["tokens"], key=lambda t: t["bbox_pt"][0])
        segments = []
        prev = None
        for t in ts:
            b = t["bbox_pt"]
            if prev is None or b[0] - prev[2] > max(9, row["h"] * 1.1):
                segments.append([])
            segments[-1].append(t)
            prev = b
        cells = [
            {
                "text": " ".join(t["text"] for t in group),
                "bbox_pt": box_union([t["bbox_pt"] for t in group]),
            }
            for group in segments
        ]
        result.append(
            {
                "text": "  ".join(c["text"] for c in cells),
                "bbox_pt": box_union([t["bbox_pt"] for t in ts]),
                "cells": cells,
                "source": "mixed"
                if len({t["source"] for t in ts}) > 1
                else ts[0]["source"],
            }
        )
    return result


def quality(ws):
    s = " ".join(t["text"] for t in ws)
    n = len(s)
    bad = sum(c == "\ufffd" or unicodedata.category(c) in {"Cc", "Co"} for c in s)
    letters = sum(c.isalnum() for c in s)
    return {
        "words": len(ws),
        "characters": n,
        "bad_char_fraction": round(bad / max(1, n), 4),
        "alnum_fraction": round(letters / max(1, n), 4),
    }


def usable(q):
    return (
        q["words"] >= 5
        and q["characters"] >= 25
        and q["bad_char_fraction"] <= 0.025
        and q["alnum_fraction"] >= 0.35
    )


def get_ocr_info(requested):
    exe = shutil.which("tesseract")
    if not exe and os.name == "nt":
        for parent in (os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
            if parent:
                p = Path(parent) / "Tesseract-OCR" / "tesseract.exe"
                if p.is_file():
                    exe = str(p)
                    break
    if not exe:
        return {
            "exe": None,
            "languages": [],
            "missing": requested.split("+"),
            "version": None,
        }
    try:
        langs = subprocess.run(
            [exe, "--list-langs"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=True,
        ).stdout.splitlines()[1:]
        langs = [x.strip() for x in langs if x.strip()]
        version = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=True,
        ).stdout.splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        return {
            "exe": None,
            "languages": [],
            "missing": requested.split("+"),
            "version": None,
        }
    active = [l for l in requested.split("+") if l in langs]
    return {
        "exe": exe,
        "languages": active,
        "missing": [l for l in requested.split("+") if l not in langs],
        "version": version,
    }


def darkness(p):
    pm = p.get_pixmap(
        matrix=fitz.Matrix(0.25, 0.25), colorspace=fitz.csGRAY, alpha=False
    )
    s = pm.samples
    return sum(v < 235 for v in s) / max(1, len(s))


def tesseract_words(p, config):
    info = config["ocr_info"]
    if not info["exe"] or not info["languages"]:
        raise RuntimeError("tesseract_or_language_unavailable")
    dpi = config["dpi"]
    scale = dpi / 72
    # Cap pixel count to prevent runaway memory on unusually large PDFs.
    scale = min(scale, math.sqrt(12_000_000 / max(1, p.rect.width * p.rect.height)))
    pm = p.get_pixmap(
        matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False
    )

    def attempt(psm):
        with tempfile.TemporaryDirectory(prefix="rtrs_v2_") as tmp:
            im = Path(tmp) / "page.png"
            pm.save(im)
            proc = subprocess.run(
                [
                    info["exe"],
                    str(im),
                    "stdout",
                    "-l",
                    "+".join(info["languages"]),
                    "--psm",
                    str(psm),
                    "-c",
                    "tessedit_create_tsv=1",
                ],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=config["ocr_timeout"],
                check=True,
            )
        out = []
        reader = csv.DictReader(
            io.StringIO(proc.stdout.lstrip("\ufeff")),
            delimiter="\t",
            quoting=csv.QUOTE_NONE,
        )
        if not {
            "text",
            "conf",
            "left",
            "top",
            "width",
            "height",
            "block_num",
            "par_num",
            "line_num",
        }.issubset(reader.fieldnames or []):
            raise RuntimeError("invalid_tesseract_tsv_header")
        for r in reader:
            try:
                t = r["text"].strip()
                conf = float(r["conf"])
                if not t or conf < 0:
                    continue
                x, y, w, h = (int(r[k]) for k in ("left", "top", "width", "height"))
                box = rect_list(
                    (
                        x * p.rect.width / pm.width,
                        y * p.rect.height / pm.height,
                        (x + w) * p.rect.width / pm.width,
                        (y + h) * p.rect.height / pm.height,
                    )
                )
                out.append(
                    token(
                        t,
                        box,
                        "ocr",
                        f"{r['block_num']}:{r['par_num']}:{r['line_num']}",
                        p.rect.width,
                        p.rect.height,
                        conf,
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
        return out

    first = attempt(3)
    first_score = sum(max(0, t["ocr_confidence_raw"] - 30) for t in first)
    if len(first) < 8 or (
        first and statistics.median(t["ocr_confidence_raw"] for t in first) < 55
    ):
        second = attempt(11)
        if sum(max(0, t["ocr_confidence_raw"] - 30) for t in second) > first_score:
            return second, 11
    return first, 3


def substantial_images(p, words):
    boxes = []
    for im in p.get_image_info():
        b = display_box(p, im["bbox"])
        if area(b) > p.rect.width * p.rect.height * 0.13:
            contained = sum(
                overlap(b, t["bbox_pt"]) > 0.7 * area(t["bbox_pt"]) for t in words
            )
            if contained < 8:
                boxes.append(b)
    return boxes


def merge_ocr(native, ocr, regions, q):
    if not usable(q):
        if ocr and usable(quality(ocr)):
            for n in native:
                n["selected"] = False
            return "ocr_tesseract"
        for o in ocr:
            o["selected"] = False
        return "native_partial"
    # Native words remain authoritative in mixed pages. Add only OCR words in a
    # substantial image without overlapping native text; avoid counting duplicates.
    for o in ocr:
        b = o["bbox_pt"]
        o["selected"] = bool(
            regions
            and any(overlap(b, r) > 0.6 * area(b) for r in regions)
            and o["ocr_confidence_raw"] >= 40
            and not any(
                overlap(b, n["bbox_pt"]) > 0.25 * min(area(b), area(n["bbox_pt"]))
                for n in native
            )
        )
    return "native_plus_ocr" if any(o["selected"] for o in ocr) else "native_text"


def extract_tables(p, enabled):
    out = []
    if not enabled:
        return out, None
    try:
        # Do not run expensive table detection on blank pages; vector-rule tables
        # are reliable enough as candidates, but not a guarantee of correctness.
        if len(p.get_drawings()) < 4:
            return out, None
        for k, t in enumerate(p.find_tables(strategy="lines").tables, 1):
            vals = t.extract()
            if len(vals) < 2 or max((len(r) for r in vals), default=0) < 2:
                continue
            if sum(bool(str(c or "").strip()) for r in vals for c in r) < 4:
                continue
            rows = []
            for i, r in enumerate(vals):
                boxes = t.rows[i].cells if i < len(t.rows) else []
                rows.append(
                    [
                        {
                            "text": str(x or "").strip(),
                            "bbox_pt": display_box(p, boxes[j])
                            if j < len(boxes) and boxes[j]
                            else None,
                        }
                        for j, x in enumerate(r)
                    ]
                )
            out.append(
                {
                    "table_number": k,
                    "bbox_pt": display_box(p, t.bbox),
                    "rows": rows,
                    "method": "pymupdf_vector_lines",
                    "status": "candidate",
                }
            )
        return out, None
    except Exception as e:
        return out, type(e).__name__


def extract_page(p, config):
    native = native_tokens(p)
    q = quality(native)
    regions = substantial_images(p, native)
    flags = []
    ocr = []
    method = "native_text"
    psm = None
    ocr_error = None
    need_ocr = not usable(q) or bool(regions)
    if need_ocr:
        if not native and darkness(p) < 0.002:
            status = "blank_candidate"
            method = "none"
            flags.append("visually_near_blank_unverified")
        elif config["ocr"] == "off":
            status = "partial" if native else "ocr_pending"
            method = "native_partial" if native else "none"
            flags.append("ocr_disabled")
        else:
            try:
                ocr, psm = tesseract_words(p, config)
                method = merge_ocr(native, ocr, regions, q)
                status = (
                    "extracted"
                    if usable(quality([t for t in native + ocr if t["selected"]]))
                    else "partial"
                )
                if method == "native_partial" or not ocr:
                    flags.append("ocr_no_usable_text")
                if config["ocr_info"]["missing"]:
                    flags.append("ocr_language_subset")
                selected_conf = [t["ocr_confidence_raw"] for t in ocr if t["selected"]]
                if selected_conf and statistics.median(selected_conf) < 60:
                    flags.append("ocr_low_median_confidence")
                if regions and method != "native_plus_ocr" and usable(q):
                    flags.append("image_region_no_additional_text")
            except Exception as e:
                ocr_error = f"{type(e).__name__}: {str(e)[:180]}"
                status = "partial" if native else "ocr_pending"
                method = "native_partial" if native else "none"
                flags.append("ocr_failed")
    else:
        status = "extracted"
    words = native + ocr
    lines = logical_lines(words)
    # Geometry text and original engine text stay separate. Native text is not
    # reconstructed from OCR nor silently normalized.
    native_text = p.get_text("text", sort=True)
    text = "\n".join(l["text"] for l in lines) if method != "none" else ""
    tables, table_error = extract_tables(p, config["tables"])
    if table_error:
        flags.append("table_detector_error")
    if method == "ocr_tesseract" and not tables:
        flags.append("scanned_table_structure_not_recovered")
    if q["bad_char_fraction"] > 0.025:
        flags.append("native_encoding_suspect")
    return {
        "page_number": p.number + 1,
        "width_pt": p.rect.width,
        "height_pt": p.rect.height,
        "rotation": p.rotation,
        "text": text,
        "native_text": native_text,
        "extraction_method": method,
        "extraction_status": status,
        "flags": flags,
        "native_quality": q,
        "selected_quality": quality([t for t in words if t["selected"]]),
        "ocr_psm": psm,
        "ocr_error": ocr_error,
        "ocr_languages": config["ocr_info"]["languages"] if ocr else [],
        "image_regions": regions,
        "table_error": table_error,
        "words": words,
        "lines": lines,
        "tables": tables,
    }


def number(raw):
    raw = raw.strip()
    if not re.fullmatch(r"[+-]?\d[\d., ]*", raw):
        return None
    if " " in raw and not re.fullmatch(r"\d{1,3}(?: \d{3})+(?:[.,]\d{1,2})?", raw):
        return None
    s = raw.replace(" ", "")
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        other = "." if dec == "," else ","
        pre, post = s.rsplit(dec, 1)
        if not (
            post.isdigit()
            and re.fullmatch(r"[+-]?\d{1,3}(?:" + re.escape(other) + r"\d{3})+", pre)
        ):
            return None
        s = pre.replace(other, "") + "." + post
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        parts = s.split(sep)
        if len(parts) > 2:
            if all(len(p) == 3 and p.isdigit() for p in parts[1:]):
                s = "".join(parts)
            else:
                return None
        elif len(parts[1]) == 3:
            return None  # thousands or fraction, no silent guess
        else:
            s = s.replace(sep, ".")
    try:
        v = float(s)
        return format(v, ".15g") if math.isfinite(v) and v >= 0 else None
    except ValueError:
        return None


def dates(raw):
    out = []
    for pat, iso in ((DATE, False), (ISO_DATE, True)):
        for m in pat.finditer(raw):
            a, b, c = map(int, m.groups())
            try:
                out.append(
                    (
                        m.start(),
                        datetime(c, b, a).date().isoformat()
                        if not iso
                        else datetime(a, b, c).date().isoformat(),
                    )
                )
            except ValueError:
                pass
    months = {
        "janeiro": 1,
        "fevereiro": 2,
        "marco": 3,
        "abril": 4,
        "maio": 5,
        "junho": 6,
        "julho": 7,
        "agosto": 8,
        "setembro": 9,
        "outubro": 10,
        "novembro": 11,
        "dezembro": 12,
    }
    for m in re.finditer(
        r"(?<!\d)(\d{1,2})\s+de\s+(" + "|".join(months) + r")\s+de\s+(\d{4})(?!\d)",
        norm(raw),
    ):
        try:
            out.append(
                (
                    m.start(),
                    datetime(int(m.group(3)), months[m.group(2)], int(m.group(1)))
                    .date()
                    .isoformat(),
                )
            )
        except ValueError:
            pass
    return [x[1] for x in sorted(set(out))]


def classify_label(s):
    n = re.sub(r"^\d+(?:\.\d+)+[.)]?\s+", "", norm(s))
    for field, names in ALIASES.items():
        for a in sorted(names, key=len, reverse=True):
            if n == norm(a):
                return field
    return None


def candidate(field, raw, p, box, source, evidence, rule):
    raw = str(raw or "").strip(" :\t\n")
    if not raw or norm(raw) in {
        "na",
        "n/a",
        "nao aplicavel",
        "-",
        "none",
        "not applicable",
        "",
    }:
        return None
    if len(raw) > 350:
        return None
    if field == "enterprise_name":
        if re.match(
            r"^(fazem parte|as fazendas|the following|members of|list of)", norm(raw)
        ):
            return None
        if norm(raw) in {
            "endereco",
            "address",
            "coordenadas",
            "coordinates",
            "endereco e coordenadas geograficas",
            "nome do produtor",
            "nome da fazenda",
            "farm name",
            "area total da propriedade",
            "propriedade",
        }:
            return None
    # Explicit crop qualifiers change the semantic field, not the wording.
    crop = re.match(r"^(soja|soy|milho|corn|maize)\s*:\s*(.+)$", raw, re.I | re.S)
    parsed_raw = crop.group(2).strip() if crop else raw
    if crop and field in {"certificate_code", "issue_date", "expiration_date"}:
        field += "_soy" if norm(crop.group(1)) in {"soja", "soy"} else "_corn"
    # Field values may contain the next label because of imperfect cell geometry.
    trailing = False
    if field.startswith(("issue_date", "expiration_date")):
        trailing = bool(
            re.search(
                r"(?:data de validade|certificate end date|expiration date)",
                norm(parsed_raw),
            )
        )
        if trailing:
            parsed_raw = re.split(
                r"\s+(?:data de validade|certificate end date|expiration date)",
                parsed_raw,
                flags=re.I,
            )[0].strip()
    if field == "member_count" and norm(parsed_raw) in {
        "individual",
        "individual site",
    }:
        return None
    value_norm = raw
    numeric = None
    flags = []
    if field in NUM_FIELDS:
        numeric = number(
            re.sub(
                r"\s*(?:ha|hectares?|ton(?:eladas)?|t)\.?$", "", parsed_raw, flags=re.I
            ).strip()
        )
        if numeric is None:
            flags.append("numeric_format_or_scope_ambiguous")
    if field.startswith(("issue_date", "expiration_date")):
        ds = dates(parsed_raw)
        if len(ds) == 1:
            value_norm = ds[0]
        else:
            flags.append("date_not_unique_or_invalid")
        if trailing:
            flags.append("adjacent_label_in_raw_value")
    if field == "audit_date_raw":
        ds = dates(raw)
        if not ds:
            flags.append("audit_date_not_normalized")
        elif len(ds) > 1 and ds[-1] < ds[0]:
            flags.append("date_range_inverted")
    if field.startswith("certificate_code"):
        v = re.sub(r"\s+", "", parsed_raw.translate(DASHES)).upper()
        if not re.fullmatch(
            r"(?:RTRS|FCIDRTRS|CUC)[A-Z0-9/.-]{3,70}", v
        ) or not re.search(r"\d", v):
            flags.append("certificate_format_unrecognized")
        else:
            value_norm = v
    return {
        "field_name": field,
        "value_raw": raw,
        "value_normalized": value_norm,
        "value_numeric": numeric,
        "page_number": p["page_number"],
        "bbox_pt": box,
        "source_extraction_method": source,
        "evidence_text": evidence,
        "rule": rule,
        "flags": flags,
        "status": "candidate_unvalidated",
        "scope": "front_matter"
        if p["page_number"] <= 4
        else "later_page_scope_unresolved",
    }


def meta_candidates(p, metadata_pages=6):
    if metadata_pages and p["page_number"] > metadata_pages:
        return []  # later pages often describe individual farms or later audit cycles
    result = []

    def add(field, raw, box, source, evidence, rule):
        if field == "member_count" and norm(raw) in {
            "risco atribuido",
            "assigned risk",
            "risk assigned",
        }:
            return
        c = candidate(field, raw, p, box, source, evidence, rule)
        if c:
            result.append(c)
            if field == "certificate_validity_raw":
                d = dates(raw)
                if len(d) == 2 and d[0] <= d[1]:
                    for f, v in zip(("issue_date", "expiration_date"), d):
                        v2 = candidate(f, v, p, box, source, evidence, "validity_range")
                        result.append(v2)

    # Labeled table cells. Each field is tied to its adjacent cell, not the entire line.
    # Resolve only explicitly delimited body/client sections for generic labels.
    section = None
    for table in p["tables"]:
        for row in table["rows"]:
            if len(row) >= 2:
                first = norm(row[0]["text"])
                filled = [c for c in row[1:] if c["text"].strip()]
                if (
                    first == "name"
                    and len(row) >= 4
                    and classify_label(row[2]["text"]) == "client_reference"
                ):
                    add(
                        "enterprise_name",
                        row[1]["text"],
                        row[1]["bbox_pt"],
                        "native_table",
                        "Name | " + row[1]["text"],
                        "client_reference_row",
                    )
                if (
                    first == "nome da organizacao"
                    and len(filled) == 1
                    and not row[1]["text"]
                    and filled[0]["bbox_pt"]
                ):
                    add(
                        "enterprise_name",
                        filled[0]["text"],
                        filled[0]["bbox_pt"],
                        "native_table",
                        row[0]["text"] + " | " + filled[0]["text"],
                        "merged_organization_row",
                    )
                if first == "nome do cliente" and filled and filled[0]["bbox_pt"]:
                    lines = filled[0]["text"].splitlines()
                    if (
                        lines
                        and norm(lines[0]).startswith(("grupo ", "fazenda "))
                        and len(lines) > 1
                    ):
                        add(
                            "enterprise_name",
                            lines[0],
                            filled[0]["bbox_pt"],
                            "native_table",
                            "Nome do Cliente | " + lines[0],
                            "client_group_first_line",
                        )
            for j, cell in enumerate(row[:-1]):
                field = classify_label(cell["text"])
                if (
                    field
                    and row[j + 1]["text"]
                    and not classify_label(row[j + 1]["text"])
                ):
                    add(
                        field,
                        row[j + 1]["text"],
                        box_union(
                            [b for b in (cell["bbox_pt"], row[j + 1]["bbox_pt"]) if b]
                        ),
                        "native_table",
                        " | ".join(c["text"] for c in row),
                        "adjacent_table_cell",
                    )
    for l in p["lines"]:
        cells = l["cells"]
        paired = re.fullmatch(
            r"Data de emiss[aã]o:?\s+(\d{2}/\d{2}/\d{4})\s+Data de validade:?\s+(\d{2}/\d{2}/\d{4})",
            l["text"],
            re.I,
        )
        if paired:
            for field, raw in zip(("issue_date", "expiration_date"), paired.groups()):
                add(field, raw, l["bbox_pt"], l["source"], l["text"], "paired_dates")
            continue
        n = norm(l["text"])
        if re.match(
            r"^\d+[.)]\s*(organismo de certificacao|certification body details)", n
        ):
            section = "auditor"
        elif re.match(
            r"^\d+[.)]\s*(organizacao (?:certificada|auditada)|client.?s details)", n
        ):
            section = "client"
        elif re.match(
            r"^\d+[.)]\s*(informacoes relativas|processo de auditoria|audit details|certification details)",
            n,
        ):
            section = None
        for j, cell in enumerate(cells):
            label = cell["text"]
            # Inline explicit colon or isolated cell followed by next cell.
            if ":" in label:
                a, b = label.split(":", 1)
                field = classify_label(a)
                if field and b.strip():
                    add(
                        field,
                        b,
                        cell["bbox_pt"],
                        l["source"],
                        l["text"],
                        "explicit_label_inline",
                    )
                elif (
                    field
                    and j + 1 < len(cells)
                    and not classify_label(cells[j + 1]["text"])
                ):
                    add(
                        field,
                        cells[j + 1]["text"],
                        box_union([cell["bbox_pt"], cells[j + 1]["bbox_pt"]]),
                        l["source"],
                        l["text"],
                        "adjacent_geometry",
                    )
            else:
                field = classify_label(label)
                if not field and norm(label) in {"name", "razao social"} and section:
                    field = "auditor" if section == "auditor" else "enterprise_name"
                if (
                    field
                    and j + 1 < len(cells)
                    and not classify_label(cells[j + 1]["text"])
                ):
                    add(
                        field,
                        cells[j + 1]["text"],
                        box_union([cell["bbox_pt"], cells[j + 1]["bbox_pt"]]),
                        l["source"],
                        l["text"],
                        "adjacent_geometry",
                    )
    # Keep both methods as corroboration but remove identical repeats from same source.
    seen = set()
    out = []
    for r in result:
        key = (r["field_name"], r["value_raw"], r["page_number"], r["rule"])
        if key not in seen:
            out.append(r)
            seen.add(key)
    return out


def criterion_candidates(p, active_principle=False):
    out = []
    seen = set()

    def add(text, box, method, kind):
        m = CRITERION.match(text)
        if not m or m.group(1) not in CRITERIA:
            return
        explicit = bool(
            re.match(
                r"^\s*(?:crit[eé]rio|criterion|indicador|indicator)\s+", text, re.I
            )
        )
        if not explicit and not active_principle:
            return
        if len(text.strip()) < 12:
            return
        k = (m.group(1), text)
        if k in seen:
            return
        seen.add(k)
        out.append(
            {
                "criterion_id": m.group(1),
                "indicator_id": f"{m.group(1)}.{m.group(2)}" if m.group(2) else None,
                "page_number": p["page_number"],
                "bbox_pt": box,
                "evidence_text": text,
                "source_extraction_method": method,
                "evidence_kind": kind,
                "validation_status": "candidate_not_interpreted",
            }
        )

    for table in p["tables"]:
        for row in table["rows"]:
            occupied = [c for c in row if c["text"]]
            if occupied:
                add(
                    " | ".join(c["text"] for c in occupied),
                    box_union([c["bbox_pt"] for c in occupied if c["bbox_pt"]]),
                    "native_table",
                    "table_row",
                )
    for i, l in enumerate(p["lines"]):
        if CRITERION.match(l["text"]):
            seq = [l]
            for nxt in p["lines"][i + 1 : i + 5]:
                if CRITERION.match(nxt["text"]):
                    break
                seq.append(nxt)
            add(
                "\n".join(x["text"] for x in seq),
                box_union([x["bbox_pt"] for x in seq]),
                l["source"],
                "line_context",
            )
    return out


def document_job(task):
    path, digest, cache, config = task
    cache = Path(cache)
    reuse = {}
    if not cache.exists() and config.get("version") == "2.0.4":
        # Only migrate native/blank pages from the identical 2.0.3 configuration.
        prev = {k: v for k, v in config.items() if k != "signature"}
        prev["version"] = "2.0.3"
        sig = hashlib.sha256(json.dumps(prev, sort_keys=True).encode()).hexdigest()[:20]
        previous = cache.parent.parent / sig / cache.name
        if previous.is_file():
            try:
                prior = json.loads(previous.read_text(encoding="utf-8"))
                if (
                    prior["document_sha256"] == digest
                    and prior["cache_signature"] == sig
                ):
                    reuse = {
                        r["page_number"]: r
                        for r in prior["pages"]
                        if r["extraction_status"] in {"extracted", "blank_candidate"}
                        and r.get("ocr_psm") is None
                        and not r.get("ocr_error")
                        and r["extraction_method"] in {"native_text", "none"}
                    }
                    for r in reuse.values():
                        r["reused_from_version"] = "2.0.3"
                        r["original_extracted_at_utc"] = prior.get("extracted_at_utc")
            except (OSError, ValueError, KeyError, TypeError):
                reuse = {}
    if cache.exists():
        try:
            old = json.loads(cache.read_text(encoding="utf-8"))
            if (
                old.get("cache_signature") == config["signature"]
                and old.get("document_sha256") == digest
                and old.get("complete")
            ):
                return {"path": str(cache), "cached": True, "error": None}
        except (ValueError, OSError):
            pass
    base = {
        "document_id": "sha256:" + digest,
        "document_sha256": digest,
        "document_path": str(path),
        "cache_signature": config["signature"],
        "version": VERSION,
        "extracted_at_utc": now(),
        "pages": [],
    }
    try:
        with fitz.open(path) as d:
            if not d.is_pdf or d.needs_pass:
                raise ValueError("invalid_or_encrypted_pdf")
            base["document_page_count"] = len(d)
            active_principle = False
            for p in d:
                if config["max_pages"] and p.number >= config["max_pages"]:
                    break
                try:
                    pp = reuse.get(p.number + 1) or extract_page(p, config)
                    pp["metadata"] = meta_candidates(pp, config["metadata_pages"])
                    if re.search(
                        r"(?im)^\s*(?:PRINC[IÍ]PIO|PRINCIPLE|PRINCIPIO)\s+[1-5]\b",
                        pp["text"],
                    ):
                        active_principle = True
                    pp["criteria"] = criterion_candidates(pp, active_principle)
                except Exception as e:
                    pp = {
                        "page_number": p.number + 1,
                        "text": "",
                        "native_text": "",
                        "extraction_method": "none",
                        "extraction_status": "error",
                        "flags": ["page_extraction_error"],
                        "error": f"{type(e).__name__}: {str(e)[:180]}",
                        "words": [],
                        "lines": [],
                        "tables": [],
                        "metadata": [],
                        "criteria": [],
                    }
                base["pages"].append(pp)
        base["complete"] = not any(
            p["extraction_status"] == "error" or "ocr_failed" in p["flags"]
            for p in base["pages"]
        )
    except Exception as e:
        base["complete"] = False
        base["error"] = f"{type(e).__name__}: {str(e)[:180]}"
    dump_atomic(cache, base)
    return {"path": str(cache), "cached": False, "error": base.get("error")}


def consensus(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["field_name"]].append(r)
    out = []
    for f, rs in sorted(groups.items()):
        # Prefer front matter, but don't erase later-scope candidates from evidence.
        front = [r for r in rs if r["scope"] == "front_matter"] or rs
        valid = [r for r in front if not r["flags"]]
        values = defaultdict(list)
        for r in valid:
            values[r["value_numeric"] or norm(r["value_normalized"])].append(r)
        if len(values) == 1 and len(valid) == len(front):
            rep = sorted(
                valid,
                key=lambda r: (
                    r["source_extraction_method"] != "native_table",
                    r["page_number"],
                ),
            )[0]
            status = "single_candidate_unvalidated"
        elif len(values) > 1:
            rep = front[0]
            status = "conflict"
        else:
            rep = front[0]
            status = "ambiguous"
        out.append(
            {
                "field_name": f,
                "status": status,
                "value_raw": rep["value_raw"] if status.startswith("single") else "",
                "value_normalized": rep["value_normalized"]
                if status.startswith("single")
                else "",
                "value_numeric": rep["value_numeric"]
                if status.startswith("single")
                else None,
                "candidate_count": len(front),
                "distinct_values": len(values),
                "page_number": rep["page_number"],
                "bbox_pt": rep["bbox_pt"],
                "evidence_text": rep["evidence_text"],
                "candidates": [
                    {
                        "value_raw": r["value_raw"],
                        "page_number": r["page_number"],
                        "flags": r["flags"],
                        "source": r["source_extraction_method"],
                    }
                    for r in front
                ],
            }
        )
    return out
