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
