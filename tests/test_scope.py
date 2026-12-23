import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.scope import apply, resolve, trace


class Scope(unittest.TestCase):
    production = "3.4.1 Registro de não-conformidades do Padrão RTRS de\nProdução e das respectivas ações"
    group = (
        "3.4.2 Registro de não-conformidades referente ao Padrão de Certificação Grupal"
    )

    def lookup(self, pages):
        return resolve({"indicators": "2.1.1"}, 2, trace(pages))

    def test_continuation(self):
        self.assertEqual(
            self.lookup(
                {1: self.production, 2: "conclusão da safra 20/21\n2.1.1 / Menor"}
            )[0],
            "production",
        )

    def test_boundary(self):
        self.assertEqual(
            self.lookup({1: self.production, 2: "2.1.1 Menor\n" + self.group})[0],
            "production",
        )
        self.assertEqual(
            self.lookup({1: self.production, 2: self.group + "\n2.1.1 Menor"})[0],
            "group",
        )
        self.assertIsNone(
            self.lookup(
                {1: self.production, 2: "2.1.1 Menor\n" + self.group + "\n2.1.1 Maior"}
            )
        )

    def test_no_assumption(self):
        for line in [
            "1. Registro de não-conformidades",
            "4. Decisão sobre a certificação",
            "Anexo I",
        ]:
            self.assertIsNone(self.lookup({1: self.production, 2: line + "\n2.1.1"}))
        self.assertIsNone(self.lookup({2: "2.1.1"}))

    def test_conflict(self):
        r = dict(
            scope_hint="group", section_hint=self.group, indicators="2.1.1", flags=""
        )
        apply(r, 2, trace({1: self.production, 2: "2.1.1"}), "r", [])
        self.assertEqual(r["scope_hint"], "unknown")
