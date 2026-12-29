import sys
import unittest
from pathlib import Path

import shapely as sh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline import chronology as c
from rtrs_pipeline import parcel_history as ph


class HistoryTests(unittest.TestCase):
    def test_name(self):
        self.assertTrue(
            ph.named("Fazenda São Bento I - Parte 1", "02 Fazenda Sao Bento João")
        )
        self.assertFalse(ph.named("Fazenda Silva", "01 Fazenda Ara João Silva"))
        self.assertFalse(ph.named("Gleba Rio", "Fazenda Rio"))

    def test_areas(self):
        self.assertEqual(ph.number(". 1.277, 32 02 Outra"), 1277.32)
        self.assertIsNone(ph.number(" 04 Fazenda X"))
        self.assertIsNone(ph.number(" sem valor"))

    def test_ambiguity(self):
        a = [
            (None, {"cod_imovel": "x", "dat_criacao": k})
            for k in ["2018", "2019", "2019", "2020", "2021"]
        ]
        self.assertEqual(
            [x["dat_criacao"] for _, x in ph.earlier(a, 2020)], ["2019", "2019"]
        )

    def test_union(self):
        a = sh.box(0, 0, 2, 1)
        b = sh.box(0, 0, 1, 1)
        self.assertEqual(ph.iou(a, b), 50)
        self.assertEqual(ph.iou(a, b.union(sh.box(1, 0, 2, 1))), 100)

    def test_coverage(self):
        a = [
            {"uid": "x", "date": "202407" + d, "valid_pct": p, "water_ha": v}
            for d, p, v in [("01", 95, 0), ("20", 94, 20)]
        ]
        mm = {("x", 12 * 2024 + i): i for i in range(12)}
        row = c.aggregate(a, mm)[0]
        self.assertEqual(
            (row["accepted"], row["water_ha"], row["rain_prev"]), (1, 0, 12)
        )
        a[0]["valid_pct"] = 94
        self.assertIsNone(c.aggregate(a, mm)[0]["water_ha"])
        with self.assertRaises(ValueError):
            c.aggregate([a[0], a[0]], mm)

    def test_window(self):
        self.assertEqual(ph.audit_start("31/08 a 04/09/2020", 2020), "2020-08-31")
        self.assertEqual(ph.audit_start("05 a 09/02/2024", 2024), "2024-02-05")
        for s in (
            "23 a 27/08/2021",
            "31/02 a 02/03/2020",
            "01 a 02/03/2020 e 03 a 05/03/2020",
            "07 a 06/03/2020",
        ):
            self.assertIsNone(ph.audit_start(s, 2020))

    def test_area_vote(self):
        v = [("a", 1300, "f", 2), ("a", 1350, "g", 2)]
        self.assertEqual(ph.resolve(v, {(1300, "f")})[0], 1300)
        for e in (set(), {(1300, "a"), (1350, "b")}, {(1400, "c")}):
            self.assertIsNone(ph.resolve(v, e)[0])
        self.assertIsNone(ph.resolve(v[:1], {(1400, "x")})[0])

    def test_roster(self):
        row = "Fazenda Verde Latitude 12°00'00'' Longitude 55°00'00'' 2.501,45"
        p = {"lat": -12, "lon": -55}
        self.assertFalse(ph.roster([row], p))
        pages = ["Área total da propriedade", row]
        self.assertEqual(ph.roster(pages, p)[0][:3], (2501.45, 2, 0.0))
        self.assertFalse(ph.roster(pages, {"lat": -12.001, "lon": -55}))

    def test_water_bounds(self):
        def run(a, b):
            return c.seasonal(
                [
                    {
                        "uid": "x",
                        "year": 2019,
                        "month": m,
                        "accepted": 2,
                        "water_ha": v,
                        "water_max": w,
                    }
                    for m, (v, w) in zip((7, 9), (a, b))
                ]
            )[0]["direction"]

        self.assertEqual(run((7, 8), (5, 6)), "queda")
        self.assertEqual(run((7, 8), (5, 7)), "indistinguível")
        self.assertEqual(run((0, 0), (1, 2)), "alta")
        self.assertEqual(run((None, None), (1, 2)), "sem par")
        with self.assertRaises(ValueError):
            c.seasonal([{"uid": "x", "year": 2019, "month": 7}] * 2)

    def test_common_pixels(self):
        import numpy as np

        mask = np.ones(100, bool)
        a = np.full(100, 4)
        a[:10] = 6
        b = a.copy()
        b[:5] = 9
        row = c.same_pixels(mask, {7: [a], 9: [b]})
        self.assertEqual(row["change"], 0)
        self.assertEqual(row["common_pct"], 95)
        b[5] = 9
        self.assertIsNone(c.same_pixels(mask, {7: [a], 9: [b]})["change"])
        b[:10] = 4
        self.assertEqual(
            c.same_pixels(mask, {7: [a, a], 9: [b, b]})["all_pairs"], "queda"
        )
        self.assertIsNone(c.same_pixels(mask, {7: [], 9: [b]})["change"])
