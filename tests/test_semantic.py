import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.analysis import classify
from rtrs_pipeline.semantic import digest, reviews, suggest
from rtrs_pipeline.storage import write


class Semantic(unittest.TestCase):
    def test_context(self):
        for text, label in [
            ("Verificados contratos de trabalho assinados.", "C"),
            ("Não foram verificados contratos de trabalho.", "U"),
            ("Verificados contratos de trabalho na maioria das fazendas.", "U"),
            ("Contratos de trabalho.", "U"),
            ("Não houve NC.", "U"),
            ("Houve NC no indicador 2.2.1.", "NC"),
            ("Houve NC no indicador 2.1.1.", "U"),
            ("Não aplicável. Não faz parte do escopo da certificação.", "NA"),
            ("0", "SE"),
            ("", "SE"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(
                    suggest("2.2", text, classify(text), "original")[0], label
                )
        self.assertEqual(
            suggest(
                "2.2",
                "Verificados contratos de trabalho.",
                "indeterminado",
                "celula_alinhada",
            )[0],
            "U",
        )
        self.assertEqual(
            suggest(
                "5.10",
                "Verificados contratos de trabalho.",
                "indeterminado",
                "original",
            )[0],
            "U",
        )

    def test_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "reviews.csv"
            k = digest("a", "1.1", "original", "texto")
            item = dict(evidence_id=k, decision="NC", reviewer="A", justification="p1")
            write(p, [item], list(item))
            self.assertEqual(reviews(p, {k: "U"})[k][0], "NC")
            for valid in [{k: "SE"}, {digest("a", "1.1", "original", "novo"): "U"}]:
                with self.assertRaises(ValueError):
                    reviews(p, valid)
            write(p, [item, item], list(item))
            with self.assertRaises(ValueError):
                reviews(p, {k: "U"})
