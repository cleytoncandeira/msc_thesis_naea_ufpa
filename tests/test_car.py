import unittest

from rtrs_pipeline import car

SQUARE = [[[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]], [[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]]]]


def feature(status, area, rings):
    return dict(properties=dict(status_imovel=status, area=area), geometry=dict(type="Polygon", coordinates=rings))


class Car(unittest.TestCase):
    def test_inside_respects_holes(self):
        self.assertEqual(list(car.inside([3, 1.5, 9], [3, 1.5, 9], SQUARE)), [True, False, False])

    def test_cancelled_registration_is_ignored(self):
        ring = [[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]]]
        doc = dict(features=[feature("CA", 10, ring), feature("PE", 50, ring), feature("AT", 300, ring), feature("AT", 900, ring)])
        (props, _), n = car.choose(doc, 2, 2)
        self.assertEqual((props["area"], n), (300, 3))
        self.assertEqual(car.choose(doc, 9, 9), (None, 0))

    def test_confrontation_uses_only_the_window_of_the_rule(self):
        parcel = dict(code="X", prodes={2016: 50, 2018: 10, 2023: 80}, fires={2019: 1, 2021: 3})
        rows = car.confront(
            {"u": 2020},
            {("u", "4.4"): ("nega", "a.pdf", "r", "t"), ("u", "4.2"): ("nega", "a.pdf", "r", "t")},
            {"u": {"L1"}},
            {"L1": parcel},
        )
        got = {r["criterion"]: (r["value"], r["evidence"]) for r in rows}
        self.assertEqual(got, {"4.4": (10, "sinal"), "4.2": (1, "sinal")})

    def test_without_property_nothing_is_concluded(self):
        rows = car.confront({"u": 2020}, {("u", "4.4"): ("nega", "", "", "")}, {"u": {"L1"}}, {})
        self.assertEqual(rows[0]["evidence"], "sem_imovel")


if __name__ == "__main__":
    unittest.main()
