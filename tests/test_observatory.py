import base64
import gzip
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline import observatory as obs


class ObservatoryTests(unittest.TestCase):
    def test_denominators(self):
        r = obs.scores(
            [{"status": k, "direct": 1, "total": 2} for k in ("C", "NC", "SE", "NA")]
        )
        self.assertEqual(
            (r["classified"], r["observed"], r["score"], r["direct"]),
            (66.667, 0, -33.333, 50),
        )
        self.assertIsNone(obs.scores([])["classified"])

    def test_navigation(self):
        page = '<a href="Revisao_RTRS.html">Ação</a>'
        s = gzip.decompress(base64.b64decode(obs.bundle(page))).decode()
        self.assertIn("rtrs:revisao", s)
        self.assertIn("Ação", s)
        self.assertNotIn(".html", s)

    def test_rank_one(self):
        coords, var, _ = obs.pca([[0, 0], [1, 1], [2, 2]])
        self.assertEqual(var, [100, 0])
        self.assertEqual(coords[1], [0, 0])

    def test_no_support(self):
        rows = [
            {"direct": 4, "events_per_audit": 2, "observed": None, "repeat_rate": None}
            for _ in range(10)
        ]
        self.assertTrue(all(x["p"] is None for x in obs.association(rows)))

    def test_duplicate_position(self):
        row = {"unit": "t", "criterion": "1.1", "status": "NA", "direct": 0, "total": 1}
        with self.assertRaisesRegex(ValueError, "grade incompleta"):
            obs.analysis([row] * 28, {"t": {}}, [])
