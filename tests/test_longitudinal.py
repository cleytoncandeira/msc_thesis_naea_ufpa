import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.longitudinal import action, notices, repeated


class Longitudinal(unittest.TestCase):
    def test_action(self):
        self.assertEqual(
            action("Não foram apresentadas ações corretivas satisfatórias."),
            "insatisfatoria",
        )
        self.assertEqual(
            action("Nenhuma ação corretiva apresentada."), "nao_apresentada"
        )
        self.assertEqual(action("Instalado cadeado."), "acao_ou_entrega_relatada")
        self.assertEqual(
            action("Será implantado procedimento."), "solicitacao_ou_plano"
        )
        self.assertEqual(action(""), "sem_descricao")

    def test_notices(self):
        self.assertEqual(next(iter(notices("2.2.1 NC encerrada.")))["nearest"], "2.2.1")
        self.assertEqual(
            next(iter(notices("NC não foi encerrada.")))["status"],
            "abertura_ou_negacao",
        )
        self.assertEqual(next(iter(notices("NC encerrada?")))["status"], "revisar")
        self.assertFalse(
            list(notices("As não conformidades são encerradas antes da visita."))
        )
        self.assertFalse(list(notices("Depósito fechado.")))

    def test_levels(self):
        x = {
            "org_key": "x",
            "name": "X",
            "site": "a",
            "year": "2020",
            "indicators": "2.2.1 2.2.1",
            "version": "3.1",
            "event_id": "1",
            "certificate": "z",
            "finding": "A",
            "sources": "A",
        }
        y = dict(x, year="2021", event_id="2")
        for b in [x, dict(y, version="4.0"), dict(y, org_key="zz"), dict(y, year="")]:
            self.assertFalse(repeated([x, b]))
        a = repeated([x, y])
        self.assertEqual(len(a), 2)
        self.assertTrue(
            all(
                r["stable_certificate"] == "sim"
                and r["events"] == 2
                and r["same_text"] == "sim"
                for r in a
            )
        )
        a = repeated([x, dict(y, site="b", certificate="", finding="B")])
        self.assertEqual(len(a), 1)
        self.assertEqual(
            (a[0]["level"], a[0]["stable_certificate"], a[0]["same_text"]),
            ("organizacao", "nao", "nao"),
        )
