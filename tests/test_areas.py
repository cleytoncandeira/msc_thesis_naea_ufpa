import unittest

from rtrs_pipeline import areas


class Areas(unittest.TestCase):
    def test_number_formats(self):
        for raw, value in (("91.461", 91461), ("3.280,00", 3280), ("18723,38", 18723.38), ("1,234.5", 1234.5), ("535,06", 535.06)):
            self.assertAlmostEqual(areas.hectares(raw), value)

    def test_history_is_split_by_audit_date(self):
        text = (
            "Datas de auditoria: 04/09/2020 Área total (ha): 100 Área cultivada (ha): 60 "
            + "x" * 300
            + " Datas de auditoria: 04/09/2021 Área total (ha): 120 Área cultivada (ha): 80"
        )
        found = {r["year"]: r["soy_ha"] for r in areas.declared([text])}
        self.assertEqual(found, {2020: 60, 2021: 80})

    def test_conflicting_values_are_left_out(self):
        text = "Área de soja a ser certificada (ha): 10 Área de soja a ser certificada (ha): 20"
        self.assertEqual(areas.declared([text]), [])

    def test_area_is_shared_between_places_without_loss(self):
        rows = [dict(holder="a", year="2023", soy_ha="900"), dict(holder="b", year="2023", soy_ha="50")]
        y = areas.territory(rows, {"a": {("MT", "1"): 2, ("BA", "2"): 1}})[2023]
        self.assertEqual(y["uf"], {"MT": 600, "BA": 300})
        self.assertEqual((y["ha"], y["unlocated"]), (950, 50))


if __name__ == "__main__":
    unittest.main()
