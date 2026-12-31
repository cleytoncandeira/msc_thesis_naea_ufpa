import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import unittest
from rtrs_pipeline.expansion import coverage, unique, mid, val


class Environment(unittest.TestCase):
    def test_missing(self):
        self.assertIsNone(val(""))
        self.assertEqual(mid([None, 0, 4]), 2)
        self.assertIsNone(mid([None]))

    def test_duplicate(self):
        with self.assertRaises((RuntimeError, ValueError, AssertionError)):
            unique([dict(id=1), dict(id=1)], ["id"])

    def test_geography(self):
        rows = [
            dict(ibge=c, pixels=n, ndvi_early=x, ndti_early=None)
            for c, n, x in [("1", 4, 0), ("1", 6, 0.3), ("2", 0, None)]
        ]
        self.assertEqual(
            coverage(rows),
            dict(n=3, valid=2, municipalities=2, covered=1, small=1, water=0),
        )
