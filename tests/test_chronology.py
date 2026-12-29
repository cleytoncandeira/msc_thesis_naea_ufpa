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
