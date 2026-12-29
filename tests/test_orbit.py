import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline import orbit as o


class OrbitTests(unittest.TestCase):
    def test_car(self):
        car = "MT-5107925-" + "ABC1" * 8
        raw = "mt-5107925-\n" + ".".join(["abc1"] * 8) + " : ÁREA DE 1.504,3201 ha"
        self.assertEqual(o.declared(raw), {car: 1504.3201})
        self.assertIsNone(o.declared(car + " outra área 103,4 ha")[car])

    def test_ambiguous(self):
        for n in [31, 33]:
            self.assertFalse(o.ids("MT-5107925-" + "A" * n))
        self.assertFalse(o.ids("MT-5107926-" + "A" * 32))

    def test_interior(self):
        a = np.ones((5, 5), dtype=bool)
        self.assertEqual(o.inside(a).sum(), 9)
        a[2, 2] = False
        self.assertFalse(o.inside(a).any())

    def test_insufficient(self):
        v = np.arange(9, dtype=float)
        mask = np.ones(9, dtype=bool)
        self.assertEqual(o.median(v, mask, 9), 4)
        v[3] = np.nan
        self.assertIsNone(o.median(v, mask, 9))

    def test_pairing(self):
        a = np.zeros((6, 6), dtype=bool)
        a[:5, :5] = True
        b = a[::-1, ::-1]
        self.assertEqual((o.inside(a) & o.inside(b)).sum(), 4)

    def test_spectral(self):
        v = o.index(np.array([3.0, 0.0]), np.array([1.0, 0.0]))
        self.assertAlmostEqual(v[0], 0.5)
        self.assertTrue(np.isnan(v[1]))

    def test_sources(self):
        self.assertEqual(sum(k.endswith(".tif") for k in o.URLS), 60)
        self.assertTrue(all("bbox" not in v.lower() for v in o.URLS.values()))
