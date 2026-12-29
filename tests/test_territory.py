import sys
import unittest
from pathlib import Path

import numpy as np
import shapely as sh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline import territory as t


class TerritoryTests(unittest.TestCase):
    def test_formats(self):
        for s in [
            "-12,5000 / -55,5000",
            "-55.5000 -12.5000",
            """55°30'00"O 12°30'00"S""",
        ]:
            self.assertEqual(next(t.parse(s))[:2], (-55.5, -12.5))

    def test_ambiguous(self):
        for s in [
            "Sorriso/MT",
            "12.5000 55.5000",
            """55°61'00"O 12°30'00"S""",
            """55°30'00"S 12°30'00"S""",
            """55°30'60"O 12°30'00"S""",
        ]:
            self.assertEqual(list(t.parse(s)), [])

    def test_rings(self):
        shapes = list(t.ring_geometries(-55.6, -12.5))
        self.assertAlmostEqual(
            sum(g.area for g in shapes), sh.union_all(shapes).area, delta=1
        )
        self.assertAlmostEqual(shapes[0].area / 10000, 314.16, delta=0.05)
        self.assertEqual(
            t.distances(
                -55.6,
                -12.5,
                np.array([[-55.6, -12.5], [-55.6, -12.52], [-55.6, -13.5]]),
            ),
            [1, 1, 0, 0, 0],
        )

    def test_overlap(self):
        a = sh.box(0, 0, 100, 100)
        self.assertEqual(t.area(a, sh.STRtree([a, a])), 1)

    def test_link(self):
        rows = [
            {"unit": "u", "year": "2020", "criterion": k, "status": "SE"}
            for k in ["4.2", "4.4", "4.5", "5.1", "5.2"] + list(map(str, range(23)))
        ]
        data = {
            "links": [{"unit": "u", "year": 2020, "point": "p", "code": "c"}] * 2,
            "annual": [{"code": "c", "year": 2020, "fires": None}],
        }
        (a,) = t.join_audits(data, rows)
        self.assertEqual(a["SE"], 28)
        self.assertIsNone(a["fires"])
        with self.assertRaises(ValueError):
            t.join_audits(data, rows + rows)
        with self.assertRaises(ValueError):
            t.join_audits(data, rows[:-1])

    def test_partial_layer(self):
        with self.assertRaises(ValueError):
            t.src.check_layer({"numberMatched": 2, "features": [{}]})
