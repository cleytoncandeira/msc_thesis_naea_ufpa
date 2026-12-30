"""Entrada única para produzir uma edição local do Observatório RTRS."""

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from rtrs_pipeline import (
    audit_blocks,
    audit_cells,
    audit_context,
    audit_events,
    audit_evidence,
    audit_identity,
    audit_registers,
    audit_signals,
    nc_history,
    page_verify,
    quality,
    warehouse,
)


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build(source, output, pdfs=None, decisions=None, verify_pdfs=None, reviews=None):
    output.mkdir(exist_ok=True, parents=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    final = output / stamp
    work = Path(tempfile.mkdtemp(dir=output, prefix=".building-"))
    try:
        if decisions:
            shutil.copyfile(decisions, work / "decisions.csv")
        if reviews:
            shutil.copyfile(reviews, work / "reviews.csv")
        if pdfs:
            source = output / "extraction" / stamp
            subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "src/rtrs_pipeline/extract.py"),
                    "--pdf-dir",
                    str(pdfs),
                    "--out-dir",
                    str(source),
                ],
                check=True,
            )
        summary = source / "summary.json"
        if summary.exists():
            info = json.loads(summary.read_text(encoding="utf-8-sig"))
            if (
                info.get("partial_pilot")
                or info.get("document_errors")
                or info.get("processed_pages") != info.get("expected_pages_selected")
            ):
                raise ValueError("A extração está incompleta. Verifique summary.json.")
        for filename in [
            "pages.jsonl",
            "documents.csv",
            "rtrs_tables.zip",
            "nc_registers.zip",
        ]:
            path = source / filename
            if path.is_file():
                shutil.copyfile(path, work / filename)
        if not (work / "pages.jsonl").exists():
            raise FileNotFoundError(
                "Indique --source com a extração ou --pdfs com os originais."
            )
        with (
            (work / "run.log").open("w", encoding="utf8") as log,
            contextlib.redirect_stdout(log),
        ):

            def step(label, fn, *args):
                print(label, file=sys.stderr, flush=True)
                print(label, flush=True)
                fn(work, *args)

            step("01 Blocos de avaliação", audit_blocks.main)
            step("02 Identificação", audit_identity.main)
            step("03 Contextos", audit_evidence.main)
            if not (work / "rtrs_tables.zip").exists():
                step("Geometria das avaliações", audit_evidence.collect_tables)
            step("04 Células e evidências", audit_cells.main)
            step("05 Menções", audit_signals.main)
            step("06 Referências e repetições", audit_context.main)
            step(
                "07 Eventos candidatos",
                audit_events.main,
                not (work / "nc_registers.zip").exists(),
            )
            step("08 Registros de NC", audit_registers.main)
            step("09 Diagnóstico", quality.main, verify_pdfs)
            step("10 DuckDB e painel", warehouse.build, stamp)
            step("11 Histórico documental de NC", nc_history.build)
            if verify_pdfs is not None:
                step("12 Conferência de tabelas", page_verify.verify, verify_pdfs)
        inputs = {
            p.name: sha(p)
            for p in work.iterdir()
            if p.name
            in ("pages.jsonl", "documents.csv", "rtrs_tables.zip", "nc_registers.zip")
        }
        if decisions:
            inputs["decisions.csv"] = sha(work / "decisions.csv")
        if reviews:
            inputs["reviews.csv"] = sha(work / "reviews.csv")
        manifest = {
            "run": stamp,
            "inputs": inputs,
            "quality": json.loads((work / "quality.json").read_text()),
            "python": sys.version,
            "duckdb": warehouse.duckdb.__version__,
            "counts": json.loads((work / "counts.json").read_text()),
        }
        (work / "manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf8"
        )
        for f in inputs:
            if (source / f).exists():
                (work / f).unlink()
        work.rename(final)
        tmp = output / (stamp + ".tmp")
        tmp.write_text(stamp, encoding="utf8")
        os.replace(tmp, output / "LATEST")
        return final
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def run_all(
    root,
    originals,
    reference=None,
    confirmation=None,
    review_model=None,
    review_timeout=180,
):
    from . import (
        analytics,
        documentary,
        evidence_review,
        full_review,
        organization_analysis,
        second_read,
        semantic_review,
        validation,
    )

    metrics = full_review.build(root, originals)
    history = nc_history.build(root)
    page_verify.verify(root, originals)
    metrics["semantic"] = semantic_review.build(root, history, originals)
    metrics["evidence"] = evidence_review.build(root, reference)
    metrics["organizations"] = organization_analysis.build(root, history)
    metrics["diagnostics"] = validation.build(
        root, history, originals, reference, confirmation
    )
    metrics["analytics"] = analytics.build(root / "full_review")
    metrics["documentary"] = documentary.build(root / "full_review", originals)
    metrics["second_read"] = second_read.build(
        root / "full_review", originals, review_model, review_timeout
    )
    return full_review.finish(root, history, metrics, originals)


def resume_review(root, originals, model, timeout, limit=0):
    from . import second_read

    out = root / "full_review"
    if not (out / "documentary.csv").is_file():
        raise SystemExit("Edição incompleta. Execute --all primeiro.")
    result = second_read.build(
        out, originals, model, timeout, limit, panel_only=not model, reuse=True
    )
    if isinstance(result, Path):
        return result
    return out / "Revisao_RTRS.html"


def synthesize(root, originals, adjudication=None):
    from . import synthesis

    return synthesis.build(root, originals, adjudication)


def observatory(root):
    from .observatory import build as integrate

    from .agents import latest

    base = root / "full_review/synthesis"
    if (base / "LATEST").is_file():
        _, manifest = latest(base)
        if {"matrix.csv", "trace.csv"} <= manifest.get("files", {}).keys():
            agents(root)
    return integrate(root)


def territorial(root, originals):
    from . import territory

    territory.build(root, originals)
    return observatory(root)


def orbital(root, originals):
    from . import orbit, territory

    if not (root / "territory/LATEST").exists():
        territory.build(root, originals)
    orbit.build(root, originals)
    return observatory(root)


def longitudinal(root, originals, sigef):
    from . import chronology

    if not sigef.is_file():
        raise SystemExit("Informe o arquivo de parcelas com --sigef")
    if (
        not (root / "territory/LATEST").exists()
        or not (chronology.edition(root / "territory") / "orbit/LATEST").exists()
    ):
        orbital(root, originals)
    chronology.build(root, originals, sigef)
    return observatory(root)


def national(root, originals, sigef):
    from .national import build

    build(root, originals, sigef)
    return observatory(root)


def landscape(root):
    from .landscape import build

    build(root)
    return observatory(root)


def agents(root, budget=0):
    from .agents import consult, run

    folder = run(root)
    if budget:
        consult(root, folder, budget)
    return folder


def brazil(root):
    from .brazil import build

    build(root)
    return observatory(root)


def consolidate(root):
    from .consolidate import build

    observatory(root)
    return build(root)


def finalize(root, originals):
    from .closing import build

    edition = build(root, originals)
    consolidate(root)
    return edition


def expand_geo(root, cache):
    from geobrasil.prepare import run
    from .agents import latest

    latest(root / "closing")
    run(root, cache)
    return consolidate(root)
