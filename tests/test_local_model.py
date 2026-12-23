import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import cleanup
from pipeline import local_model as lm


class Pilot(unittest.TestCase):
    def setUp(self):
        self.row = dict(
            block_id="a",
            criterion_id="4.5",
            pdf="p",
            origin="original",
            marker_page="1",
            version_hint="4.0",
            possible_blank="False",
            passage="Foi apresentado mapa da propriedade.",
        )
        self.response = dict(
            status="C",
            principal=self.row["passage"],
            cruzada="",
            justificativa="simulada",
        )

    def test_cross(self):
        rows = [self.row, dict(self.row, criterion_id="5.2", block_id="b")]
        self.assertFalse(next(lm.packets(rows))["support"])
        self.assertFalse(list(lm.packets([dict(self.row, version_hint="mixed")])))
        self.assertFalse(list(lm.packets([dict(self.row, origin="abertura")])))
        rows[1]["block_id"] = "a"
        self.assertEqual(len(list(lm.packets(rows))), 5)

    def test_reject(self):
        p = next(lm.packets([self.row]))
        for k in ("principal", "cruzada"):
            with self.assertRaises(ValueError):
                lm.check(p, dict(self.response, **{k: "frase adulterada"}))
        with self.assertRaises(ValueError):
            lm.check(p, dict(self.response, principal=""))

    def test_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lm.write(root / "results.csv", [self.row], list(self.row))

            def fake(path, payload=None):
                if path == "tags":
                    return dict(models=[dict(name="qwen3:8b", digest="simulado")])
                return dict(
                    message=dict(
                        content=json.dumps(
                            dict(self.response, principal=["P1"], cruzada=[])
                        )
                    )
                )

            with patch.object(lm, "api", side_effect=fake) as m:
                lm.run(root, 0)
                self.assertFalse(m.called)
                lm.run(root, 1)
                lm.run(root, 1)
                self.assertEqual(len(lm.read(root / "model_suggestions.csv")), 2)
                self.assertEqual(m.call_count, 4)

    def test_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            (r / "scripts" / "old").mkdir(parents=True)
            (r / "scripts" / "test.py").touch()
            (r / "data").mkdir()
            cleanup(r)
            self.assertFalse((r / "scripts" / "old").exists())
            self.assertTrue((r / "scripts" / "test.py").exists())
            self.assertTrue((r / "data").exists())

    def screen(self, code, text, status):
        return lm.guard(
            dict(indicator=code, direct=text), dict(status=status, principal=text)
        )["status"]

    def test_report50(self):
        ban = "A prática da caça e pesca é proibida na fazenda. Evidenciado placas de aviso."
        water = "Verificado em visitas e por mapas que as matas estão presentes nos rios. Não foram identificados pontos de remoção da vegetação natural em áreas ciliares."
        self.assertEqual(
            self.screen(
                "4.5.1",
                "Mapa com áreas abertas consolidadas, vegetação nativa e cursos d’água.",
                "C",
            ),
            "U",
        )
        self.assertEqual(self.screen("4.5.2", ban, "NC"), "U")
        self.assertEqual(self.screen("4.5.3", ban, "C"), "U")
        self.assertEqual(self.screen("5.2.1", water, "C"), "U")
        self.assertEqual(self.screen("5.2.2", water, "NC"), "NA")
        self.assertEqual(
            self.screen(
                "5.2.2", water + " Contudo, houve remoção em outra fazenda.", "NC"
            ),
            "U",
        )

    def test_controls(self):
        self.assertEqual(
            self.screen(
                "4.5.1",
                "Mapa com áreas de produção, vegetação nativa e cursos de água.",
                "C",
            ),
            "C",
        )
        self.assertEqual(
            self.screen("4.5.2", "Constatada NC no indicador 4.5.2.", "NC"), "NC"
        )
        self.assertEqual(
            self.screen("4.5.2", "Constatada NC no indicador 4.5.3.", "NC"), "U"
        )
        self.assertEqual(
            self.screen("5.2.2", "Nada foi informado sobre o plano.", "NC"), "U"
        )

    def test_numbered(self):
        p = next(lm.packets([self.row]))
        p["direct"] = "Primeira evidência. Segunda frase. Terceira evidência."
        data, _ = lm.request_packet(p)
        r = dict(self.response, principal=["P1", "P3"], cruzada=[])
        self.assertEqual(
            lm.decode(p, data, r)["principal"],
            "Primeira evidência.\nTerceira evidência.",
        )
        for ids in [["P4"], ["X1"], ["P1", "P1"], [], "P1"]:
            with self.assertRaises(ValueError):
                lm.decode(p, data, dict(r, principal=ids))

    def test_failure_is_not_vote(self):
        self.assertEqual(lm.failure("Citação não localizada")["model_status"], "")
        self.assertEqual(lm.failure("erro")["control"], "erro_tecnico")

    def test_second_block(self):
        self.assertEqual(
            self.screen(
                "5.2.2",
                "Não há áreas ciliares de onde a vegetação natural tenha sido removida.",
                "NA",
            ),
            "NA",
        )

    def test_contradiction(self):
        t = "NC registrada para 4.5.1."
        r = lm.guard(
            dict(indicator="4.5.1", direct=t),
            dict(status="NC", principal=t, justificativa="Não configura infração."),
        )
        self.assertEqual(r["status"], "U")
