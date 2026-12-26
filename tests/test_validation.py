import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.validation import classify, extract, neighbors, score, search


class ValidationTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(
            extract([(2, "Nome da Organização: Alpha País: Brasil")])[:2],
            ("Alpha", "2"),
        )
        self.assertFalse(extract([(2, "Nome da Organização: País: Padrões RTRS")])[0])
        self.assertFalse(
            extract(
                [
                    (2, "Nome da Organização: Alpha País: Brasil"),
                    (3, "Nome da Organização: Beta País: Brasil"),
                ]
            )[0]
        )

    def test_dates(self):
        self.assertEqual(
            extract([(1, "Data da Auditoria: 18/03/2024 a 20/03/2024")])[2],
            "18/03/2024 a 20/03/2024",
        )
        self.assertFalse(extract([(1, "Data da próxima auditoria: 18/03/2024")])[2])
        self.assertFalse(
            extract(
                [
                    (1, "Data da auditoria: 22/01/2022"),
                    (2, "Data da auditoria: 24/02/2023"),
                ]
            )[2]
        )
        self.assertEqual(
            extract([(1, "Fecha Auditoria 12, 13 y 14 de junio de 2024")])[2],
            "12, 13 y 14 de junio de 2024",
        )

    def test_conflicting_name(self):
        p = {"cert_key": "X", "org_key": "Y"}
        h = {"support": "nome_codigo_mesma_pagina"}
        r = {"reason": "identidade", "date": "2023"}
        self.assertEqual(classify(r, p, h), "certificado_data")
        self.assertEqual(classify(r, p, {}), "identidade")
        self.assertEqual(
            classify(dict(r, date="2022 a 2023"), p, h), "certificado_sem_data"
        )
        self.assertEqual(classify(dict(r, reason="blank"), p, h), "blank")

    def test_climate(self):
        r = {
            "pattern_a": "vento|umidade",
            "pattern_b": "registro",
            "topic": "Clima na aplicação",
        }
        for word in ("comunidade", "evento"):
            self.assertFalse(search([("x", "registro " + word)], r)[1])
        self.assertEqual(search([("x", "sem registro de vento")], r), ("x", "x"))

    def test_exclusions(self):
        a = [
            {"reference": "incerto", "base": "sim"},
            {"reference": "nao", "base": "nao"},
        ]
        m = score(a, "base", "todas", "amostra")
        self.assertEqual(
            (m["tn"], m["n"], m["uncertain"], m["precision"]), (1, 1, 1, "")
        )

    def test_other_documents(self):
        rows = [
            {
                "text_id": str(i),
                "finding": s,
                "criterion": "1.1",
                "indicator": "1.1.1",
                "reference": "sim",
                "expanded": "nao",
                "version": "3.1",
            }
            for i, s in enumerate(
                [
                    "plano de manejo anterior",
                    "plano de manejo posterior",
                    "plano de manejo novo",
                    "plano de manejo anterior",
                ]
            )
        ]
        neighbors(rows, {"0": {"A"}, "1": {"A"}, "2": {"B"}, "3": {"C"}})
        self.assertEqual(rows[0]["neighbor"], "2")
        self.assertEqual(rows[0]["hybrid"], "sim")
