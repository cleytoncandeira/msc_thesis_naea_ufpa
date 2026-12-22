"""Entrada única para produzir uma edição local do Observatório RTRS."""

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from rtrs_pipeline import (
    audit_blocks,
    audit_cells,
    audit_context,
    audit_events,
    audit_evidence,
    audit_identity,
    audit_registers,
    audit_signals,
    warehouse,
)


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build(source, output, pdfs=None):
    output.mkdir(exist_ok=True, parents=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    final = output / stamp
    work = Path(tempfile.mkdtemp(dir=output, prefix=".building-"))
    try:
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
            step("09 DuckDB e painel", warehouse.build, stamp)
        inputs = {
            p.name: sha(p)
            for p in work.iterdir()
            if p.name
            in ("pages.jsonl", "documents.csv", "rtrs_tables.zip", "nc_registers.zip")
        }
        manifest = dict(
            run=stamp,
            inputs=inputs,
            python=sys.version,
            duckdb=warehouse.duckdb.__version__,
            counts=json.loads((work / "counts.json").read_text()),
        )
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--source", type=Path, default=ROOT / "outputs/extraction_v203")
    src.add_argument("--pdfs", type=Path)
    src.add_argument("--open", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/observatorio")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    dest = args.output.resolve()
    folder = (
        dest / (dest / "LATEST").read_text().strip()
        if args.open
        else build(args.source.resolve(), dest, args.pdfs)
    )
    page = folder / "Observatorio_RTRS.html"
    if not page.is_file():
        raise FileNotFoundError(page)
    print(page)
    if not args.no_browser:
        webbrowser.open(page.as_uri())


if __name__ == "__main__":
    main()
