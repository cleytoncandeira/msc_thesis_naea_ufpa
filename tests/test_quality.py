import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.quality import index, reason, suggestion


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
