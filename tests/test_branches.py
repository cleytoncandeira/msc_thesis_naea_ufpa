import unittest

from rtrs_pipeline import branches, members


class Branches(unittest.TestCase):
    def test_area_check(self):
        self.assertEqual(branches.area_check({3118.0}, 3000), "confere")
        self.assertEqual(branches.area_check({3118.0}, 352), "car_menor")
        self.assertEqual(branches.area_check({500.0}, 3000), "car_maior")
        self.assertEqual(branches.area_check(set(), 3000), "sem_area_lida")

    def test_road_and_km_are_not_area(self):
        self.assertEqual(members.areas_in("BR 163 Km 776 | 9.893,6 | 2016 | 13.344"), [9893.6, 13344.0])

    def test_same_property_counts_once_and_phases_follow_the_audits(self):
        parcel = dict(code="X", mapped_ha=1000, prodes={2018: 10, 2021: 20, 2024: 30}, fires={}, status="AT", created="")
        row = dict(car="X", year=2020, farm="Damo", group="G", area_check="confere", certificate="c",
                   coordinates="1", satellite_4_4=10, satellite_4_2=0, verdict_4_4="nega", verdict_4_2="")
        rows = [row, dict(row, farm="Fazenda Damo"), dict(row, year=2022, satellite_4_4=30)]
        result = branches.analyse(rows, {"X": parcel})
        self.assertEqual(len(result["items"]), 1)
        x = result["items"]["X"]
        self.assertEqual([branches.total(x, "prodes", w) for w in branches.PHASES], [10, 20, 30])
        self.assertEqual(result["crossing"]["4.4", "nega", True], 2)


if __name__ == "__main__":
    unittest.main()
