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
                return dict(message=dict(content=json.dumps(self.response)))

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
