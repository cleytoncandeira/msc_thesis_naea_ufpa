import unittest

from rtrs_pipeline import geodata, panel

LAT0 = -13.0


def square(x, y, side):
    return [[x, y], [x + side, y], [x + side, y + side], [x, y + side], [x, y]]


def cover(*polygons):
    return geodata.union(*geodata.intervals(list(polygons), LAT0, 4000))


class GeometryTest(unittest.TestCase):
    def test_area_of_known_cell(self):
        # 0,1° x 0,1° perto de 13°S no GRS80 ≈ 12 006 ha
        area = geodata.hectares(cover([square(-56, -13, 0.1)]), LAT0)
        self.assertAlmostEqual(area, 12006, delta=60)

    def test_overlap_counts_once_and_hole_is_removed(self):
        one = geodata.hectares(cover([square(-56, -13, 0.1)]), LAT0)
        twice = geodata.hectares(cover([square(-56, -13, 0.1)], [square(-56, -13, 0.1)]), LAT0)
        holed = geodata.hectares(cover([square(-56, -13, 0.1), square(-55.975, -12.975, 0.05)]), LAT0)
        self.assertAlmostEqual(twice, one, places=3)
        self.assertAlmostEqual(holed / one, 0.75, delta=0.01)

    def test_intersection_and_points(self):
        a = cover([square(-56, -13, 0.1)])
        b = cover([square(-55.95, -13, 0.1)])
        half = geodata.hectares(geodata.intersect(a, b), LAT0)
        self.assertAlmostEqual(half / geodata.hectares(a, LAT0), 0.5, delta=0.01)
        hit = geodata.inside([(-55.95, -12.95), (-55.0, -12.95)], [square(-56, -13, 0.1)])
        self.assertEqual(hit.tolist(), [True, False])

    def test_bootstrap_is_deterministic(self):
        self.assertEqual(panel.interval([3, 1, 4], [1, 1, 0]), panel.interval([3, 1, 4], [1, 1, 0]))
        self.assertIsNone(panel.interval([1], [0]))

    def test_geo_check_flags_divergence(self):
        rows = [dict(variable="fires", previous=10, recomputed=11, difference_pct=10.0)]
        self.assertEqual(panel.geo_summary(rows)[0]["status"], "falha")


if __name__ == "__main__":
    unittest.main()
