import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.evidence_review import (
    NEAR,
    PARTS,
    QUESTIONS,
    WATER,
    evaluate,
    locate,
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
