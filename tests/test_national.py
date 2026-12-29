import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import shapely as sh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline import national as n


class NationalTests(unittest.TestCase):
    def single(self, s):
        (r,) = list(n.coords(s))
        return r[1:]

    def test_axes(self):
        self.assertEqual(
            self.single("""50°30'00"W e 15°00'00"S""")[1:], ("", -50.5, -15)
        )
        self.assertEqual(
            self.single("""W50°30'00", S15°00'00" """)[1:], ("", -50.5, -15)
        )
        self.assertEqual(
            self.single("""15°0.00'S Longitude: 50°30.00'O""")[1:], ("", -50.5, -15)
        )
        self.assertEqual(self.single("""15°00'00"N 50°30'00"W""")[-1], 15)

    def test_malformed(self):
        self.assertEqual(self.single("""12°61'2"S 50°00'00"W""")[1], "ângulo inválido")
        self.assertEqual(
            self.single("""12°00'2"S 50°00'00"S""")[1], "hemisfério ambíguo"
        )
        self.assertEqual(list(n.coords("AGR-01.2020 20/10/2021")), [])
        self.assertEqual(self.single("-10.1234 -25.1234")[1], "fora da janela")

    def test_inference(self):
        self.assertIn("inferido", self.single("""10°01'00" 51°10'00" """)[0])
        self.assertIn("inferido", self.single("Cidade/MT 14,111111 -56,222222")[0])
        self.assertEqual(self.single("-50,50000 Lat. -15,00000")[-2:], (-50.5, -15))
        self.assertEqual(
            self.single("S: - 15,1234567 89 W: - 54,3333333 444444")[-2:],
            (-54.333333, -15.123457),
        )
        self.assertEqual(self.single("- 50.50000° - 15.00000°")[-2:], (-50.5, -15))

    def test_spatial(self):
        fixture = (
            {"fields": ["CD_MUN", "NM_MUN", "SIGLA_UF"]},
            None,
            [sh.to_wkb(sh.box(-51, -16, -50, -15))],
            [["1"], ["Sul"], ["GO"]],
        )
        obs = [
            {
                "pdf": "d",
                "lon": x,
                "lat": -15.5,
                "method": "decimal",
                "context": "Local/MT",
                "issue": "",
            }
            for x in [-50.5, -50.5, -50]
        ]
        with (
            patch.object(
                n.pyogrio,
                "read_info",
                return_value={"crs": "EPSG:4674", "features": 5501},
            ),
            patch.object(
                n.pyogrio.raw,
                "read",
                side_effect=[fixture]
                + [({"fields": []}, None, n.np.array([], dtype=object), [])] * 4,
            ),
        ):
            result = n.spatial(obs, "fixture")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["mentions"], 2)
        self.assertTrue(result[0]["uf_conflict"])
        self.assertTrue(obs[-1]["issue"])

    def test_fire_inside(self):
        shape = sh.box(0, 0, 1, 1)
        result = n.in_parcels({"a": shape}, [0, 0.5, 1, 3], [0, 0.5, 1, 3], 2021)
        self.assertEqual(result, [{"parcel": "a", "year": 2021, "inside": 1}])
        self.assertEqual(n.in_parcels({}, [], [], 2020), [])
