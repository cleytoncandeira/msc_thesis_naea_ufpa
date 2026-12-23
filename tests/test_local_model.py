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
        self.row = {
            "block_id": "a",
            "criterion_id": "4.5",
            "pdf": "p",
            "origin": "original",
            "marker_page": "1",
            "version_hint": "4.0",
            "possible_blank": "False",
            "passage": "Foi apresentado mapa da propriedade.",
        }
        self.response = {
            "status": "C",
            "principal": self.row["passage"],
            "cruzada": "",
            "justificativa": "simulada",
        }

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
                    return {"models": [{"name": "qwen3:8b", "digest": "simulado"}]}
                return {
                    "message": {
                        "content": json.dumps(
                            {
                                k: {
                                    "resposta": "sim",
                                    "principal": ["P1"],
                                    "cruzada": [],
                                }
                                for k in payload["format"]["required"]
                            }
                        )
                    }
                }

            with patch.object(lm, "api", side_effect=fake) as m:
                lm.run(root, 0)
                self.assertFalse(m.called)
                lm.run(root, 1)
                lm.run(root, 1)
                self.assertEqual(len(lm.read(root / "model_suggestions.csv")), 2)
                self.assertEqual(m.call_count, 4)
                lm.run(root, 0)
                self.assertEqual(len(lm.read(root / "model_conditions.csv")), 9)
                self.assertEqual(len(lm.read(root / "pilot_audit.csv")), 2)

    def test_timeout_resume(self):
        attempts = []

        def fake(path, payload=None):
            if path == "tags":
                return {"models": [{"name": "qwen3:8b", "digest": "same"}]}
            keys = payload["format"]["required"]
            attempts.append(keys[0])
            if len(attempts) <= 2:
                raise TimeoutError("timed out")
            return {
                "message": {
                    "content": json.dumps(
                        {
                            k: {"resposta": "incerto", "principal": [], "cruzada": []}
                            for k in keys
                        }
                    )
                }
            }

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(lm, "api", side_effect=fake),
        ):
            root = Path(tmp)
            lm.write(root / "results.csv", [self.row], list(self.row))
            lm.run(root, 2)
            rows = lm.read(root / "model_suggestions.csv")
            self.assertEqual(rows[0]["control"], "erro_tecnico")
            self.assertEqual(rows[0]["status"], "U")
            self.assertEqual(rows[1]["indicator"], "4.5.2")
            self.assertEqual(len(lm.read(root / "model_conditions.csv")), 5)
            lm.run(root, 1)
            self.assertEqual(attempts, ["mapa", "mapa", "plano", "mapa"])
            self.assertEqual(len(lm.read(root / "model_conditions.csv")), 9)
            self.assertEqual(len(list((root / "model_cache").glob("*.json"))), 2)

    def assess(self, code, text, vote="sim", direct=True):
        row = dict(self.row, criterion_id=code.rsplit(".", 1)[0], passage=text)
        packet = next(p for p in lm.packets([row]) if p["indicator"] == code)
        packet["support"] = "Apoio externo."
        data, schema = lm.request_packet(packet)
        answers = {
            k: {
                "resposta": vote,
                "principal": ["P1"] if direct else [],
                "cruzada": ["X1"],
            }
            for k in schema["required"]
        }
        return lm.evaluate(packet, data, answers)[0]["status"]

    def test_conditions(self):
        t = "O mapa mostra vegetação nativa, produção e hidrografia."
        self.assertEqual(self.assess("4.5.1", t), "C")
        self.assertEqual(self.assess("4.5.1", t, direct=False), "U")
        self.assertEqual(
            self.assess("4.5.1", t.replace("produção", "áreas abertas")), "U"
        )
        self.assertEqual(self.assess("4.5.2", "Há proibição de caça.", "nao"), "U")
        self.assertEqual(
            self.assess("4.5.2", "NC no indicador 4.5.2.", "incerto"), "NC"
        )
        self.assertEqual(self.assess("4.5.2", "NC no indicador 4.5.3.", "incerto"), "U")
        self.assertEqual(
            self.assess("4.5.2", "Sem NC no indicador 4.5.2.", "incerto"), "U"
        )

    def test_trigger(self):
        t = "Não foram identificados pontos de remoção em áreas ciliares."
        self.assertEqual(self.assess("5.2.2", t, "nao"), "NA")
        self.assertEqual(self.assess("5.2.2", t, "incerto"), "U")
        self.assertEqual(self.assess("5.2.2", "Nada consta.", "nao"), "U")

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
            {"indicator": code, "direct": text}, {"status": status, "principal": text}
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
            {"indicator": "4.5.1", "direct": t},
            {
                "status": "NC",
                "principal": t,
                "justificativa": "Não configura infração.",
            },
        )
        self.assertEqual(r["status"], "U")


class PilotReview(unittest.TestCase):
    def test_mentions(self):
        from rtrs_pipeline.pilot_review import mentions

        p = {
            "block_id": "b",
            "pdf": "p",
            "page": "1",
            "criterion": "4.5",
            "direct": "NC Fazenda A: nos mapas faltam cursos d'gua/Correção: mapas apresentados. NC Fazenda B: falta plano de fauna.",
        }
        a, b = mentions([p, p])
        self.assertEqual(a["indicator"], "4.5.1")
        self.assertEqual(a["correction"], "mapas apresentados.")
        self.assertEqual(b["indicator"], "4.5.2")
        self.assertEqual(b["closure"], "revisar")
        for t in ("Sem NC.", "Não houve não conformidade.", "Possível NC?"):
            self.assertFalse(mentions([dict(p, direct=t)]))
        a = mentions([dict(p, direct="NC relativa ao item 5.2.1 na fazenda.")])[0]
        self.assertEqual((a["indicator"], a["linkage"]), ("5.2.1", "explicito"))
        self.assertEqual(
            mentions([dict(p, direct="NC sem código.")])[0]["linkage"], "revisar"
        )

    def test_negative_and_ocr(self):
        from rtrs_pipeline.pilot_review import screen

        def check(code, k, v, t):
            return screen(
                code, k, v, {"principal": t, "cruzada": ""}, lm.ABSENT, lm.PRESENT
            )[0]

        self.assertEqual(
            check("5.2.2", "retirada", "nao", "Não há captação de água."), "incerto"
        )
        self.assertEqual(
            check(
                "5.2.2",
                "retirada",
                "nao",
                "Não foi evidenciada remoção de mata ciliar.",
            ),
            "nao",
        )
        self.assertEqual(
            check(
                "4.5.3", "especies", "nao", "Proibida a caça de espécies protegidas."
            ),
            "incerto",
        )
        self.assertEqual(
            check("4.5.1", "agua", "sim", "Os mapas indicam cursos d'gua."), "sim"
        )
        self.assertEqual(
            check("4.5.1", "vegetacao", "sim", "O CAR indica vegetação nativa."),
            "incerto",
        )
