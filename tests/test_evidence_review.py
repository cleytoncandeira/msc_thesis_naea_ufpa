import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.evidence_review import (
    NEAR,
    PARTS,
    QUESTIONS,
    WATER,
    coverage,
    evaluate,
    locate,
    question_bank,
    sentences,
)


class EvidenceTest(unittest.TestCase):
    def test_context(self):
        def search(text):
            a = {"criterion_id": "4.5", "marker_page": "2", "passage": text}
            return locate([(a, sentences(a))], ["mapa", WATER])[2]

        self.assertEqual(search("Mapa dos rios."), "Mapa dos rios.")
        self.assertFalse(search("Mapa de salários."))
        self.assertFalse(search("Mapa da produção. Rios e fontes."))
        self.assertTrue(search("Não existe mapa dos rios."))
        for k, v in PARTS.items():
            self.assertEqual(set(v), set(QUESTIONS[k]))
        for k, others in NEAR.items():
            self.assertNotIn(k, others)
            for a in others:
                self.assertIn(k, NEAR[a])

    def test_reference(self):
        r = {"item": "x", "reference": "sim", "reviewer": "a", "basis": "trecho"}

        def compare(rows):
            return evaluate({"x"}, rows, {"x": "nao"})

        self.assertEqual(compare([r])["agreement"], 0)
        self.assertIsNone(compare([])["agreement"])
        self.assertIsNone(compare([dict(r, reference="incerto")])["agreement"])
        for bad in [[r, r], [dict(r, item="y")], [dict(r, basis="")]]:
            with self.assertRaises(ValueError):
                compare(bad)


class CatalogTest(unittest.TestCase):
    def test_catalog(self):
        from rtrs_pipeline.full_review import catalog

        bank = question_bank(catalog())
        self.assertEqual(len(bank), 214)
        self.assertNotEqual(bank["3.1", "2.1.6"], bank["4.0", "2.1.6"])
        self.assertTrue(all(len(q) >= 2 for q in bank.values()))
        self.assertEqual(sum(len(q) for (v, i), q in bank.items() if v == "4.0"), 229)

    def test_missing_or_duplicate(self):
        import tempfile

        a = {
            "version": "4.0",
            "indicator": "1.2.1",
            "condition": "a",
            "block_id": "b",
            "route": "direto",
        }
        bank = {("4.0", "1.2.1"): ["a", "b"]}
        blocks = {"b": {"1.2": {"route": "screen", "version": "4.0"}}}
        with tempfile.TemporaryDirectory() as d:
            for bad in [[a], [a, a]]:
                with self.assertRaises(ValueError):
                    coverage(bad, bank, blocks, Path(d))
            self.assertEqual(
                coverage([a, dict(a, condition="b")], bank, blocks, Path(d))[
                    "processed_pairs"
                ],
                1,
            )

    def test_waiver(self):
        from rtrs_pipeline.full_review import catalog

        specs = question_bank(catalog())["3.1", "3.2.2"]
        x = {
            "criterion_id": "3.2",
            "marker_page": "1",
            "passage": "Os usuários tradicionais não abrem mão dos direitos.",
        }
        self.assertEqual(
            [bool(locate([(x, sentences(x))], p)[2]) for _, _, p in specs],
            [False, False, True],
        )
