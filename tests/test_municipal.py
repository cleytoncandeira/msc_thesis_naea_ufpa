import unittest

import numpy as np

from rtrs_pipeline import municipal
from rtrs_pipeline.coordinates import parse


class NationalTest(unittest.TestCase):
    def test_names_join_across_sources(self):
        self.assertEqual(municipal.key("Santa Bárbara d'Oeste", "SP"), municipal.key("SANTA BÁRBARA D'OESTE", "SP"))
        self.assertNotEqual(municipal.key("Sorriso", "MT"), municipal.key("Sorriso", "PA"))

    def test_point_takes_majority_municipality(self):
        x = np.array([-55.0] * 6 + [-55.3] * 6, dtype=np.float32)
        y = np.array([-12.0] * 12, dtype=np.float32)
        who = np.array([1] * 6 + [2] * 6, dtype=np.int32)
        found, km = municipal.locate(-55.01, -12.0, (x, y, who))
        self.assertEqual(found, 1)
        self.assertLess(km, 2)

    def test_coordinates_in_brazil(self):
        text = "Fazenda em 55º52’23,06”W e 13º45’9,76”S; sede -23.550520, -46.633308; fora 10.000000, 20.000000"
        points = [(x, y) for x, y, _, _ in parse(text, municipal.BRAZIL)]
        self.assertEqual(points, [(-55.873072, -13.752711), (-46.633308, -23.55052)])


if __name__ == "__main__":
    unittest.main()
