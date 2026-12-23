import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.quality import index, reason, recover, scope


def suggestion(ctx):
    return recover(ctx, {})[1]


class Quality(unittest.TestCase):
    def test_duplicate(self):
        row = dict(block_id="a", criterion_id="2.1")
        with self.assertRaises(ValueError):
            index([row, row])

    def test_missing(self):
        self.assertEqual(reason("missing", "mixed_columns", 0), "sem_tabela_detectada")
        self.assertEqual(reason("missing", "mixed_columns", 1), "sem_correspondencia")
        self.assertEqual(reason("missing", "heading", 0), "titulo_sem_resposta_isolada")
        self.assertEqual(reason("placeholder", "mixed_columns", 1), "sem_letras")
        self.assertEqual(reason("ambiguous", "mixed_columns", 1), "multiplas_celulas")
        with self.assertRaises(ValueError):
            reason("new", "heading", 1)

    def test_review_only(self):
        for text in (
            "Cumplimiento Se verifican documentos",
            "De acordo com entrevista realizada",
        ):
            ctx = dict(
                layout="heading",
                boundary="next_marker",
                raw_context="1.1 Regra\n" + text,
            )
            self.assertEqual(suggestion(ctx), text)
            self.assertFalse(suggestion(dict(ctx, boundary="page_limit")))
            self.assertFalse(suggestion(dict(ctx, layout="mixed_columns")))
            self.assertFalse(
                suggestion(dict(ctx, raw_context="1.1 Regra\nSem informação"))
            )

    def test_template(self):
        ctx = dict(
            layout="heading",
            boundary="section",
            criterion_id="3.2",
            block_id="a#1",
            raw_context="Regra.\nA fazenda apresentou documentos.",
        )
        for donors, expected in [({"a", "b"}, ""), ({"b", "c"}, "titulo_repetido")]:
            self.assertEqual(recover(ctx, {("3.2", "regra."): donors})[0], expected)

    def test_scope(self):
        self.assertEqual(scope("Milho Responsável", False), "milho")
        self.assertEqual(scope("Milho Responsável Soja Responsável", True), "revisar")
        self.assertEqual(scope("Soja Responsável", True), "soja_remete_a_checklists")

    def test_footer(self):
        text = "De acordo com entrevista ao gestor."
        ctx = dict(
            layout="heading",
            boundary="section",
            raw_context="Regra.\n"
            + text
            + "\nRelatório Resumo Público\nGC FORM IT 016-06\nAuditoria RTRS Aprovado em 2021",
        )
        self.assertEqual(suggestion(ctx), text)


class Residual(unittest.TestCase):
    def test_zero(self):
        from rtrs_pipeline.quality import zero_only

        row = dict(block_id="x", criterion_id="5.9", value="0")
        self.assertEqual(zero_only([row, row]), {("x", "5.9")})
        self.assertFalse(zero_only([row, dict(row, value="outra")]))

    def test_boundary(self):
        from rtrs_pipeline.quality import bounded

        body = "Não há campos de produção de sementes na propriedade."
        ctx = dict(
            criterion_id="5.11",
            raw_context="CRITÉRIO 5.11 - Prevenir novas\ndoenças.\n"
            + body
            + "\nREQUISITOS DE CADEIA DE CUSTÓDIA PARA PRODUTORES\noutro texto",
        )
        self.assertEqual(bounded(ctx), body)
        self.assertFalse(bounded(dict(ctx, criterion_id="5.1")))

    def test_reference(self):
        from rtrs_pipeline.quality import bounded

        ctx = dict(
            criterion_id="4.4",
            raw_context="(Criterio 4.4).\nCumplimiento anterior\nCriterio 4.4: Expansión\nCumplimiento verificado por imágenes",
        )
        self.assertEqual(bounded(ctx), "Cumplimiento verificado por imágenes")

    def test_aligned(self):
        from rtrs_pipeline.spatial import adjacent

        text = "Resposta documental sobre as práticas de manejo."
        t = dict(
            rows=[["CRITÉRIO 5.1", text]], cells=[[[0, 0, 10, 10], [10, 0, 25, 10]]]
        )
        ctx = dict(criterion_id="5.1")
        self.assertEqual(adjacent(ctx, dict(tables=[t]))[1], text)
        self.assertFalse(adjacent(dict(criterion_id="5.10"), dict(tables=[t]))[1])
        self.assertFalse(
            adjacent(
                ctx,
                dict(
                    tables=[
                        t,
                        dict(
                            t,
                            rows=[
                                ["5.1", "Outra resposta sobre o manejo da propriedade."]
                            ],
                        ),
                    ]
                ),
            )[1]
        )

    def test_dated(self):
        from rtrs_pipeline.quality import dated

        ctx = dict(
            criterion_id="2.3",
            raw_context="Auditoria Novembro 2022\n2.3  " + ("texto " * 22),
        )
        self.assertEqual(dated(ctx, dict(tables=[]))[0], "fragmento_datado")
        self.assertFalse(dated(dict(ctx, criterion_id="2.4"), dict(tables=[]))[0])


class Verify(unittest.TestCase):
    def test_original(self):
        import hashlib
        import tempfile

        import fitz

        from rtrs_pipeline.quality import verify_cells

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with fitz.open() as doc:
                doc.new_page().insert_text((40, 40), "0")
                doc.save(root / "a.pdf")
            row = dict(
                pdf="a.pdf",
                block_id="sha256:"
                + hashlib.sha256((root / "a.pdf").read_bytes()).hexdigest()
                + "#1",
                page="1",
                bbox="[10,10,100,100]",
            )
            verify_cells(root, [row])
            for bad in (
                dict(row, block_id="other"),
                dict(row, bbox="[150,150,200,200]"),
            ):
                with self.assertRaises(ValueError):
                    verify_cells(root, [bad])
