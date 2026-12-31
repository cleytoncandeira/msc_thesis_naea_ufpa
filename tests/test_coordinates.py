import unittest

from rtrs_pipeline import municipal
from rtrs_pipeline.coordinates import parse


def read(text, loose=False):
    return [(x, y) for x, y, _, _ in parse(text, municipal.BRAZIL, loose)]


class CoordinatesTest(unittest.TestCase):
    def test_reads_tables_without_hemisphere(self):
        text = "Latitude (N/S) Longitude (L/O) 46°39’57,3  08°40’44,5 Fazenda A 4.435,72 7  8 45°46’48,4  08°17’31,1"
        self.assertEqual(read(text), [(-46.665917, -8.679028), (-45.780111, -8.291972)])

    def test_reads_decimals_with_degree_sign(self):
        self.assertEqual(read("Fazenda B -8.597150° -46.639218° 1.767,90"), [(-46.639218, -8.59715)])

    def test_areas_are_not_coordinates(self):
        self.assertEqual(read("Área 12.345 e 46.822,00 ha; 8.135828 toneladas 55.0715"), [])

    def test_columns_between_need_loose_reading(self):
        text = "BALSAS - MA 46.14611 10.029,98 7.531,00 24.344,11 8.124330°"
        self.assertEqual(read(text), [])
        self.assertEqual(read(text, loose=True), [(-46.14611, -8.12433)])

    def test_invalid_minutes_are_refused(self):
        self.assertEqual(read("08°73'58,3 46°32'05,6"), [])


if __name__ == "__main__":
    unittest.main()
