import json
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline import agents as a


class TeamTests(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.base = self.root / "full_review/synthesis"
        self.base.mkdir(parents=True)
        self.matrix = [
            dict(
                unit="u", criterion=c, status="SE", reason="insuficiente", sources="p1"
            )
            for c in a.codes
        ]
        self.trace = [
            dict(
                pdf="x",
                page=1,
                event_id=str(k),
                source_id=str(k),
                scope="unknown",
                indicators="1.1",
                route="revisar",
            )
            for k in (1, 2)
        ]

    def fixture(self):
        d = self.root / "stage"
        d.mkdir()
        for k, v in [("matrix", self.matrix), ("trace", self.trace)]:
            a.write(d / (k + ".csv"), v, list(v[0]))
        m = dict(
            states=dict(SE=len(a.codes)),
            files={f.name: a.digest(f) for f in d.iterdir()},
        )
        path = d / "manifest.json"
        path.write_text(json.dumps(m))
        stamp = a.digest(path)[:16]
        d.rename(self.base / stamp)
        (self.base / "LATEST").write_text(stamp)
        return self.base / stamp

    def test_cache_and_grouping(self):
        self.fixture()
        f = a.run(self.root)
        self.assertEqual(a.run(self.root), f)
        r = a.current(self.root)
        self.assertEqual(r["inference"]["score"], -100)
        self.assertEqual(r["review"]["queue"][0]["events"], 2)
        self.assertFalse(r["exploration"]["available"])
        self.assertFalse(r["review"]["scientific_validation"])
        self.assertEqual(r["model_calls"], 0)

    def test_input_change(self):
        self.fixture()
        f = a.run(self.root)
        self.trace[0]["scope"] = "group"
        self.fixture()
        self.assertIsNone(a.current(self.root))
        self.assertNotEqual(a.run(self.root), f)
        self.assertEqual(a.current(self.root)["review"]["queue"][0]["events"], 1)
        self.assertTrue(f.is_dir())

    def test_reject_partial(self):
        self.matrix.pop()
        self.fixture()
        with self.assertRaises(ValueError):
            a.run(self.root)
        self.assertFalse((self.root / "agents/LATEST").exists())

    def test_reject_corruption(self):
        folder = self.fixture()
        f = a.run(self.root)
        (f / "report.json").write_text("{}")
        with self.assertRaises(ValueError):
            a.current(self.root)
        (folder / "trace.csv").write_text("")
        with self.assertRaises(ValueError):
            a.run(self.root)

    def test_reject_mismatched_denominator(self):
        with self.assertRaises(ValueError):
            a.review(
                dict(states={}, reasons={}),
                dict(pages=[]),
                dict(available=True, sets=dict(todos=[], explicitos=[], unicos=[])),
                dict(causal=False, environment=[]),
            )

    def test_cache_integrity(self):
        with closing(sqlite3.connect(":memory:")) as db:
            b = a.Bus(db, "v")
            b.ask("a", "b", "j", [], lambda: 1)
            self.assertEqual(b.ask("a", "b", "j", [], lambda: 2), 1)
            self.assertEqual(b.ask("a", "b", "j", [1], lambda: 2), 2)
            db.execute("UPDATE cache SET value='0'")
            with self.assertRaises(ValueError):
                b.ask("a", "b", "j", [], lambda: 1)

    def test_no_denominator(self):
        self.assertIsNone(a.inference(dict(states={"NA": 1}, positions=1))["score"])

    def test_local_retrieval(self):
        rows = []
        for k, (pdf, scope, ind) in enumerate(
            [
                ("x", "unknown", "1"),
                ("x", "group", "1"),
                ("y", "group", "2"),
                ("z", "custody", "1"),
            ]
        ):
            rows.append(
                dict(
                    pdf=pdf,
                    scope=scope,
                    indicators=ind,
                    finding="ausência de registros escolares",
                    event_id=str(k),
                    source_id=str(k),
                    page="3",
                )
            )
        f = self.root / "trace.csv"
        a.write(f, rows, list(rows[0]))
        hits = a.local_team.neighbors(f)
        self.assertEqual([r["pdf"] for r in hits[0]["matches"]], ["z"])

    def test_local_budget(self):
        from unittest.mock import patch

        mod = a.local_team
        rows = [dict(source_id=str(i), finding=str(i) * 700) for i in range(4)]
        links = [
            dict(source=str(i), matches=[dict(source=str(i + 2))]) for i in range(2)
        ]
        f = self.root / "trace.csv"
        a.write(f, rows, list(rows[0]))
        with (
            patch.object(mod, "local_digest", return_value="abc"),
            patch.object(mod, "compare", return_value="incerto") as model,
        ):
            first = mod.second_opinion(self.root, f, links, 1)
            self.assertEqual(first["pending"], 1)
            self.assertEqual(len(model.call_args.args[0]["A"]), 600)
            again = mod.second_opinion(self.root, f, links, 1)
            self.assertEqual(again["pending"], 0)
            self.assertEqual(again["reused"], 1)
            self.assertEqual(model.call_count, 2)
        with patch.object(mod, "api", side_effect=TimeoutError):
            self.assertEqual(mod.second_opinion(self.root, f, links, 1)["requests"], 0)

    def test_refuse_cloud_or_invalid(self):
        from unittest.mock import patch

        mod = a.local_team
        with patch.object(
            mod,
            "api",
            return_value={
                "models": [
                    {
                        "name": mod.MODEL,
                        "details": {"format": "gguf"},
                        "remote_host": "host",
                    }
                ]
            },
        ):
            with self.assertRaises(RuntimeError):
                mod.local_digest()
        with patch.object(
            mod,
            "api",
            return_value={"done": True, "message": {"content": '{"tema":"NC"}'}},
        ):
            with self.assertRaises(ValueError):
                mod.compare({})
