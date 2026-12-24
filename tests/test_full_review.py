import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.full_review import catalog, edition, match, proposal


class Coverage(unittest.TestCase):
    def test_catalog(self):
        rows = catalog()
        self.assertEqual(sum(x["version"] == "3.1" for x in rows), 106)
        self.assertEqual(
            len({x["topic"] for x in rows if x["indicator"] == "2.1.6"}), 2
        )

    def test_version(self):
        t = [(2, "Soja Responsável\nVersão 3.1")]
        self.assertEqual(edition(t, "unknown")[0], "3.1")
        self.assertEqual(edition(t, "4.0")[0], "mixed")
        self.assertEqual(
            edition([(1, "Padrão de grupo versão 4.0")], "unknown")[0], "unknown"
        )

    def test_match(self):
        rule = {"indicator": "1.1.1", "pattern_a": "leis", "pattern_b": "conhec"}
        self.assertEqual(match(rule, "1.1.1", allow_code=False)[0], "sem_sinal")
        for s, status in [
            ("1.1.1", "codigo"),
            ("1.1.10", "sem_sinal"),
            ("1.1.1.2", "sem_sinal"),
            ("Não conhece as leis", "tema"),
            ("Leis. Conhecimento", "sem_sinal"),
            (" ", "sem_trecho"),
        ]:
            self.assertEqual(match(rule, s)[0], status)

    def test_proposal(self):
        r = {"scope": "production", "method": "review", "farm_candidate": ""}
        c = {
            "status": "suporte_geometrico",
            "candidate": "Fazenda A",
            "hash_match": "True",
        }
        self.assertEqual(proposal(r, c), ("geometria", "Fazenda A"))
        self.assertEqual(proposal(dict(r, scope="group"), c)[1], "")
        self.assertEqual(proposal(r, dict(c, hash_match="False"))[1], "")
        self.assertEqual(
            proposal(dict(r, method="heading", farm_candidate="B"), c)[0], "conflito"
        )
        self.assertFalse(r["farm_candidate"])
