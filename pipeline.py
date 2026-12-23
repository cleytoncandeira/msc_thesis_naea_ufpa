"""Entrada única para produzir uma edição local do Observatório RTRS."""

import argparse
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from rtrs_pipeline.runner import build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--source", type=Path, default=ROOT / "outputs/extraction_v203")
    src.add_argument("--pdfs", type=Path)
    src.add_argument("--open", action="store_true")
    parser.add_argument(
        "--verify-pdfs",
        type=Path,
        help="Conferir células com zero na pasta dos PDFs originais",
    )
    parser.add_argument("--decisions", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/observatorio")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    dest = args.output.resolve()
    folder = (
        dest / (dest / "LATEST").read_text().strip()
        if args.open
        else build(
            args.source.resolve(),
            dest,
            args.pdfs,
            args.decisions,
            args.verify_pdfs,
            args.reviews,
        )
    )
    page = folder / "Observatorio_RTRS.html"
    if not page.is_file():
        raise FileNotFoundError(page)
    print(page)
    if not args.no_browser:
        webbrowser.open(page.as_uri())


if __name__ == "__main__":
    main()
