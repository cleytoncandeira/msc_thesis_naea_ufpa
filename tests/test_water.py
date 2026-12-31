import unittest

import numpy as np

from rtrs_pipeline import water


class Water(unittest.TestCase):
    def scene(self, width):
        size = 500
        scl = np.full((size, size), 5, dtype=np.uint8)
        green, red, edge, swir = (np.full((size, size), v, dtype=np.uint16) for v in (800, 900, 1000, 2000))
        river = slice(250, 250 + width)
        green[river], red[river], edge[river], swir[river] = 900, 1100, 1100, 300
        return scl, green, red, edge, swir

    def test_river_is_measured_without_its_banks(self):
        hectares, ndti, ndci, valid = water.water_values(*self.scene(5), 0)
        self.assertAlmostEqual(ndti, 0.1)
        self.assertAlmostEqual(ndci, 0.0)
        self.assertGreater(hectares, 2)
        self.assertEqual(valid, 100)

    def test_narrow_stream_is_not_measured(self):
        hectares, ndti, _, _ = water.water_values(*self.scene(2), 0)
        self.assertEqual((hectares, ndti), (0.0, None))

    def test_same_site_before_and_during(self):
        row = dict(site="a", season="seca (jun-set)", water_ha=3, ndci=0, valid_pct=90)
        rows = [dict(row, year=2019, ndti=-0.1), dict(row, year=2021, ndti=0.0)]
        result = water.summarise(rows, {"a": dict(years={2021}, verdicts={2021: "C"})})
        cell = result["paired"]["seca (jun-set)", "ndti"]
        self.assertEqual((cell["n"], cell["up"]), (1, 1))
        self.assertIn("Água visível", water.page(result))


if __name__ == "__main__":
    unittest.main()
