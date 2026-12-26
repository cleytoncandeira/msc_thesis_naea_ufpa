import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.analytics import balance, intervals, ranks, ward


class AnalyticsTest(unittest.TestCase):
    def test_score(self):
        x = balance({"C": 4, "NC": 1, "SE": 1, "U": 4, "NA": 3})
        self.assertEqual(
            (x["score"], x["coverage"], x["low"], x["high"]), (33.333, 60, -20, 60)
        )

    def test_unresolved(self):
        self.assertIsNone(balance({"U": 2})["score"])
        self.assertIsNone(balance({"NA": 1})["coverage"])
        self.assertEqual(balance({"C": 1, "NC": 1})["score"], 0)

    def test_ties(self):
        self.assertEqual(ranks([2, 1, 1, 3]), [0.5, -1, -1, 1.5])

    def test_groups(self):
        g, q = ward([[0, 1, 0, 0, 0]] * 4 + [[1, 0, 0, 0, 0]] * 3)
        self.assertEqual(sorted(map(len, g)), [3, 4])
        self.assertEqual(sum(x["selected"] for x in q), 1)
        self.assertFalse(ward([[0, 1, 0, 0, 0]] * 8)[0])

    def test_boot(self):
        rows = [
            {"org_key": str(i), "resolved": 1, "C": 1, "NC": 0, "SE": 0}
            for i in range(9)
        ]
        self.assertEqual(intervals(rows), [100, 100])
        self.assertEqual(intervals(rows[:5]), [None, None])
