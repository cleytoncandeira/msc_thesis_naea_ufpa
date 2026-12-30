"""Entrada única para produzir uma edição local do Observatório RTRS."""

import argparse
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from rtrs_pipeline import identity_review, local_model


def build(*args):
    """Edição completa. Bibliotecas de PDF e banco são carregadas só aqui."""
    from rtrs_pipeline.runner import build as run

    return run(*args)


def latest_edition(dest):
    """Edição publicada em LATEST."""
    return dest / (dest / "LATEST").read_text().strip()


def show(page, no_browser):
    print(page)
    if not no_browser:
        webbrowser.open(Path(page).resolve().as_uri())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group()
    src.add_argument(
        "--finalize",
        action="store_true",
        help="Rever citações, cruzar CAR e auditorias e fechar a análise",
    )
    src.add_argument(
        "--consolidate",
        action="store_true",
        help="Recriar painel, agentes e banco consolidado sem baixar fontes brutas",
    )
    src.add_argument(
        "--brazil",
        action="store_true",
        help="Comparar o acervo com a soja e sinais ambientais nas 27 UFs",
    )
    src.add_argument(
        "--agents",
        action="store_true",
        help="Executar equipe local sobre a síntese mais recente",
    )
    src.add_argument(
        "--landscape",
        action="store_true",
        help="Cruzar CAR, PRODES, focos e água com o inventário nacional local",
    )
    src.add_argument("--source", type=Path, default=ROOT / "outputs/extraction_v203")
    src.add_argument("--pdfs", type=Path)
    src.add_argument(
        "--nc-history",
        action="store_true",
        help="Reconciliar NC da última edição sem extrair PDFs",
    )
    src.add_argument(
        "--territory",
        action="store_true",
        help="Cruzar o piloto de MT e abrir o observatório",
    )
    src.add_argument(
        "--orbit",
        action="store_true",
        help="Cruzar perímetros SICAR e imagens Sentinel-2 no piloto de MT",
    )
    src.add_argument(
        "--longitudinal",
        action="store_true",
        help="Cruzar SIGEF, histórico CAR, Sentinel e CHIRPS",
    )
    src.add_argument(
        "--national",
        action="store_true",
        help="Inventário nacional, pontos, SIGEF, chuva e focos",
    )
    parser.add_argument(
        "--sigef",
        type=Path,
        default=ROOT / "data/external_data/sigef-registro-imoveis.parquet",
    )
    src.add_argument("--open", action="store_true")
    src.add_argument(
        "--observatory",
        action="store_true",
        help="Gerar e abrir o HTML unificado da síntese atual",
    )
    src.add_argument(
        "--all", action="store_true", help="Conferir a última edição e os originais"
    )
    parser.add_argument(
        "--verify-pdfs",
        type=Path,
        help="Conferir PDFs originais, inclusive viradas de página de NC",
    )
    parser.add_argument("--decisions", type=Path)
    parser.add_argument("--reviews", type=Path)
    src.add_argument(
        "--identity-pilot",
        type=int,
        help="Revisar menções de fazendas via Ollama local",
    )
    src.add_argument(
        "--panel",
        action="store_true",
        help="Recalcular camadas geográficas e gerar o painel autônomo",
    )
    src.add_argument(
        "--figures",
        action="store_true",
        help="Gerar figuras científicas do último painel (requer matplotlib)",
    )
    src.add_argument(
        "--fetch-geo",
        action="store_true",
        help="Baixar malha municipal, PRODES e NDVI dos locais auditados (usa internet)",
    )
    src.add_argument(
        "--fetch-water",
        action="store_true",
        help="Baixar do Sentinel-2 a água visível no raio dos locais auditados (usa internet)",
    )
    src.add_argument(
        "--corpus",
        action="store_true",
        help="Analisar o acervo inteiro, com identidade resolvida por regra",
    )
    src.add_argument(
        "--results",
        action="store_true",
        help="Consolidar e conferir os resultados da síntese, sem reler PDFs",
    )
    src.add_argument(
        "--catalog-data",
        action="store_true",
        help="Registrar hashes das fontes externas em data/catalog",
    )
    src.add_argument(
        "--verify-data",
        action="store_true",
        help="Conferir as fontes externas contra o catálogo",
    )
    src.add_argument(
        "--pilot",
        type=int,
        help="Última edição. Zero prepara dados, valor positivo limita chamadas locais",
    )
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/observatorio")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--reference",
        type=Path,
        help="Referência externa para a amostra de recuperação com --all",
    )
    parser.add_argument(
        "--confirmation",
        type=Path,
        help="Segunda amostra fora da calibração para --all",
    )
    parser.add_argument(
        "--review-model",
        help="Ollama local, por exemplo qwen3:8b. Requer --all ou --review-only",
    )
    src.add_argument(
        "--review-only",
        action="store_true",
        help="Abrir edição parcial sem modelo ou retomar com --review-model",
    )
    parser.add_argument(
        "--review-timeout",
        type=int,
        default=180,
        help="Segundos de inatividade do Ollama",
    )
    parser.add_argument(
        "--review-limit",
        type=int,
        default=0,
        help="Limite de posições com --review-only, zero para todas",
    )
    src.add_argument(
        "--synthesis",
        action="store_true",
        help="Consolidar microanálise e benchmarks locais após --all",
    )
    parser.add_argument(
        "--adjudication",
        type=Path,
        help="Referência externa da amostra cega da síntese",
    )
    parser.add_argument(
        "--local-pairs",
        type=int,
        default=0,
        help="Com --agents, limite de comparações novas via Qwen3 8B local",
    )
    args = parser.parse_args()
    if args.local_pairs < 0 or (args.local_pairs and not args.agents):
        parser.error("--local-pairs exige --agents e valor não negativo")
    if args.adjudication and not args.synthesis:
        parser.error("--adjudication exige --synthesis")
    if args.review_timeout <= 0:
        parser.error("Tempo deve ser positivo")
    if args.review_limit < 0 or (
        args.review_limit and not (args.review_only and args.review_model)
    ):
        parser.error("Use limite positivo com --review-only e --review-model")
    if args.review_model and not (args.all or args.review_only):
        parser.error("--review-model requer --all ou --review-only")
    if args.reference and not args.all:
        parser.error("--reference requer --all")
    if args.confirmation and not args.all:
        parser.error("--confirmation requer --all")
    dest = args.output.resolve()
    if args.catalog_data or args.verify_data:
        from rtrs_pipeline import datalake

        if args.catalog_data:
            print(len(datalake.catalog(ROOT)), "fontes catalogadas")
        else:
            print(datalake.verify(ROOT), "fontes conferidas")
        return
    if args.fetch_geo:
        from rtrs_pipeline import fetch_national

        print(fetch_national.run(dest, latest_edition(dest), args.source))
        return
    if args.fetch_water:
        from rtrs_pipeline import water

        print(water.run(dest, latest_edition(dest), args.source))
        return
    if args.corpus:
        from rtrs_pipeline import corpus

        originals = args.verify_pdfs or ROOT / "data/external_data/audit_reports"
        print(corpus.build(latest_edition(dest), originals) / "ACERVO.md")
        return
    if args.results:
        from rtrs_pipeline import findings

        print(findings.build(latest_edition(dest)) / "RESULTADOS.md")
        return
    if args.panel:
        from rtrs_pipeline import findings, panel

        edition = latest_edition(dest)
        findings.build(edition)
        page = panel.build(dest, edition, args.source) / "Observatorio.html"
        print(page)
        show(page, args.no_browser)
        return
    if args.figures:
        from rtrs_pipeline import figures

        print(figures.build(latest_edition(dest)))
        return
    if args.finalize:
        from rtrs_pipeline.runner import finalize

        root = latest_edition(dest)
        print(
            finalize(
                root, args.verify_pdfs or ROOT / "data/external_data/audit_reports"
            )
        )
        if not args.no_browser:
            webbrowser.open((root / "Observatorio_Integrado_RTRS.html").as_uri())
        return
    if args.consolidate:
        from rtrs_pipeline.runner import consolidate

        root = latest_edition(dest)
        print(consolidate(root))
        if not args.no_browser:
            webbrowser.open((root / "Observatorio_Integrado_RTRS.html").as_uri())
        return
    if args.brazil:
        from rtrs_pipeline.runner import brazil

        page = brazil(latest_edition(dest))
        show(page, args.no_browser)
        return
    if args.agents:
        from rtrs_pipeline.runner import agents

        print(agents(latest_edition(dest), args.local_pairs))
        return
    if args.landscape:
        from rtrs_pipeline.runner import landscape

        page = landscape(latest_edition(dest))
        show(page, args.no_browser)
        return
    if args.longitudinal or args.national:
        from rtrs_pipeline.runner import longitudinal, national

        folder = latest_edition(dest)
        page = (national if args.national else longitudinal)(
            folder,
            args.verify_pdfs or ROOT / "data/external_data/audit_reports",
            args.sigef,
        )
        show(page, args.no_browser)
        return
    if args.observatory or args.territory or args.orbit:
        from rtrs_pipeline.runner import observatory, orbital, territorial

        folder = latest_edition(dest)
        page = (
            (orbital if args.orbit else territorial)(
                folder, args.verify_pdfs or ROOT / "data/external_data/audit_reports"
            )
            if args.territory or args.orbit
            else observatory(folder)
        )
        show(page, args.no_browser)
        return
    if args.synthesis:
        from rtrs_pipeline.runner import synthesize

        folder = latest_edition(dest)
        print(
            synthesize(
                folder,
                args.verify_pdfs or ROOT / "data/external_data/audit_reports",
                args.adjudication,
            )
        )
        return
    if args.review_only:
        from rtrs_pipeline.runner import resume_review

        folder = latest_edition(dest)
        print(
            resume_review(
                folder,
                args.verify_pdfs or ROOT / "data/external_data/audit_reports",
                args.review_model,
                args.review_timeout,
                args.review_limit,
            )
        )
        return
    if args.all:
        from rtrs_pipeline.runner import run_all

        folder = latest_edition(dest)
        print(
            run_all(
                folder,
                args.verify_pdfs or ROOT / "data/external_data/audit_reports",
                args.reference,
                args.confirmation,
                args.review_model,
                args.review_timeout,
            )
        )
        return
    if args.identity_pilot is not None:
        if args.identity_pilot < 0:
            parser.error("Limite negativo")
        folder = latest_edition(dest)
        from rtrs_pipeline.runner import nc_history

        out = nc_history.build(folder)
        identity_review.run(out, args.identity_pilot)
        print(out)
        return
    if args.nc_history:
        folder = latest_edition(dest)
        from rtrs_pipeline.runner import nc_history, page_verify

        print(nc_history.build(folder))
        if args.verify_pdfs is not None:
            checks = page_verify.verify(folder, args.verify_pdfs)
            print(
                "Linhas com suporte geométrico",
                sum(x["status"] == "suporte_geometrico" for x in checks),
                "de",
                len(checks),
            )
        return
    if args.pilot is not None:
        if args.pilot < 0:
            parser.error("Limite negativo")
        folder = latest_edition(dest)
        local_model.run(folder, args.pilot)
        print(folder)
        return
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
    if args.open and (folder / "Observatorio_Integrado_RTRS.html").is_file():
        page = folder / "Observatorio_Integrado_RTRS.html"
    if not page.is_file():
        raise FileNotFoundError(page)
    show(page, args.no_browser)


if __name__ == "__main__":
    main()
