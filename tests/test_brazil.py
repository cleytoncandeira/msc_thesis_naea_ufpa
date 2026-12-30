import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.brazil import aggregate, flags


class BrazilTests(unittest.TestCase):
    def test_filters(self):
        p = [
            dict(point="a", ibge="1", explicit=True, uf_conflict=True),
            dict(point="b", ibge="1", explicit=False, uf_conflict=False),
            dict(point="c", ibge="2", explicit=True, uf_conflict=False),
        ]
        static, strict, annual = flags(
            dict(
                points=p,
                observations=[
                    dict(point="a", year="2021"),
                    dict(point="b", year="2021"),
                    dict(point="c", year=""),
                ],
            )
        )
        self.assertEqual(static, {"1": 2, "2": 1})
        self.assertEqual(strict, {"2"})
        self.assertEqual(annual, {2021: {"1"}})

    def test_denominator(self):
        def row(t, n):
            return dict(
                tonnes=t,
                harvest_ha=1,
                points=n,
                strict=0,
                same_year=0,
                fires=1,
                polygons=2,
            )

        a = aggregate([row(30, 3), row(70, 0), row(None, 2), row(0, 1)])
        self.assertEqual((a["points_n"], a["producers"], a["points_pct"]), (1, 2, 30))
        self.assertEqual(a["fires"], 4)
        self.assertIsNone(aggregate([row(None, 1)])["points_pct"])
