import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.domain import codes
from rtrs_pipeline.semantic_review import FACTS, infer


class Semantic(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(set(FACTS), set(codes))
        s = "As propriedades demonstram o direito de uso da terra através de escrituras."
        self.assertEqual(infer("1.2", s, "3.1", "screen", []), "C_documental_proposto")
        for phrase in (
            "Não " + s,
            "Sem documentos. " + s,
            s + " Porém falta matrícula.",
        ):
            self.assertFalse(infer("1.2", phrase, "3.1", "screen", []).startswith("C_"))
        self.assertEqual(infer("1.2", s, "3.1", "screen", ["ref"]), "revisar_registro")
        self.assertEqual(
            infer("1.2", s, "mixed", "version_review", []), "revisar_escopo"
        )

    def test_exact(self):
        s = "Informação correspondente ao Critério: 5.1 suficientes para demonstrar o cumprimento com a Interpretação Nacional Brasileira do RTRS V 4.0."
        self.assertEqual(infer("5.1", s, "4.0", "screen", []), "C_declarado")
        for k, v in [("5.2", "4.0"), ("5.1", "3.1")]:
            self.assertNotEqual(infer(k, s, v, "screen", []), "C_declarado")

    def test_negative(self):
        self.assertEqual(
            infer(
                "5.6",
                "Não há o uso de agroquímicos listados nas convenções de Estocolmo e Roterdã.",
                "4.0",
                "screen",
                [],
            ),
            "ausencia_uso_restrito",
        )
        self.assertEqual(
            infer("5.9", "Não registram as condições climáticas", "4.0", "screen", []),
            "revisar_ressalva",
        )
