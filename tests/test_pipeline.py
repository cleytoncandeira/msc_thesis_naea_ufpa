import sys
import tempfile
import unittest
from pathlib import Path

import duckdb
import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pipeline
from rtrs_pipeline.audit_blocks import codes
from rtrs_pipeline.audit_context import links
from rtrs_pipeline.audit_signals import detect


class PipelineTest(unittest.TestCase):
    def test_status(self):
        for text, expected in [
            ("Não foram encontradas não conformidades", "negated"),
            ("NC encerrada", "closure_reported"),
            ("NC permanece aberta", "explicitly_open"),
            ("NC não foi encerrada", "check_negation"),
        ]:
            self.assertEqual(next(detect(text))["signal"], expected)

    def test_cross_reference(self):
        self.assertEqual(
            links(" nos indicadores 5.5.1 e 5.9.2"), [("5.5.1", ""), ("5.9.2", "")]
        )

    def test_pdf_to_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdfs = base / "pdfs"
            pdfs.mkdir()
            with fitz.open() as doc:
                page = doc.new_page()
                page.insert_text((35, 35), "PRINCÍPIO 1: Conformidade Legal")
                for i, c in enumerate(codes):
                    page.insert_text(
                        (35, 55 + 26 * i), f"CRITÉRIO {c} - Norma de teste", fontsize=9
                    )
                    page.insert_text(
                        (35, 66 + 26 * i),
                        "Evidenciado o registro em documento </script> de teste.",
                        fontsize=9,
                    )
                doc.save(pdfs / "test.pdf")
            dest = base / "out"
            run = pipeline.build(None, dest, pdfs)
            self.assertEqual((dest / "LATEST").read_text(), run.name)
            with duckdb.connect(str(run / "rtrs.duckdb"), read_only=True) as db:
                self.assertEqual(
                    db.execute("select count(*) from evidence").fetchone()[0], 28
                )
                self.assertEqual(
                    db.execute("select count(*) from candidates").fetchone()[0], 0
                )
            self.assertNotIn(
                "documento </script>",
                (run / "Observatorio_RTRS.html").read_text(encoding="utf8"),
            )
            with self.assertRaises(FileNotFoundError):
                pipeline.build(base / "absent", dest)
            self.assertEqual((dest / "LATEST").read_text(), run.name)
