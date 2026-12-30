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

    def test_broken_columns(self):
        t = "-12.345 678 -50.234 567"
        self.assertEqual(list(n.coords(t)), [])
        self.assertEqual(self.single("Lat Long " + t)[-2:], (-50.234567, -12.345678))
        self.assertEqual(self.single("S 15o00'00'' W 50o30'00''")[-2:], (-50.5, -15))
        self.assertEqual(self.single("S 15o70'00'' W 50o30'00''")[1], "ângulo inválido")
        self.assertEqual(list(n.coords("-10.55 -45.99")), [])
        self.assertEqual(self.single("Latitude -10.55 -45.99")[-2:], (-45.99, -10.55))

    def test_landscape_grid(self):
        from rtrs_pipeline import landscape as l

        rows = [
            dict(id="p", year=y, loss_ha=1, ha=3, interior_ha=0, fires=0)
            for y in range(2017, 2026)
        ]
        w = [dict(id="p")]
        l.validate(rows, w, {"p"})
        for bad in [
            rows[:-1],
            rows + [rows[0]],
            rows[:-1] + [rows[0]],
            rows[:-1] + [dict(rows[-1], interior_ha=2)],
        ]:
            with self.assertRaises(ValueError):
                l.validate(bad, w, {"p"})
        with self.assertRaises(ValueError):
            l.validate(rows, [], {"p"})

    def test_circle(self):
        from rtrs_pipeline import landscape as l

        g = l.circle(-54.0, -14.0)
        self.assertTrue(g.contains(sh.Point(-54.0, -14.0)))
        self.assertAlmostEqual(l.project(g).area / 10000, 314.16, delta=0.1)

    def test_pagination(self):
        from rtrs_pipeline import landscape as l
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp:
            f = Path(temp) / "batch.json"
            f.write_text('{"numberMatched":10000}')
            self.assertEqual(l.batch_files(f), (10000, [f]))
            f.write_text('{"numberMatched":10001}')
            self.assertEqual(
                [p.suffix for p in l.batch_files(f)[1]], [".sorted0", ".sorted10000"]
            )
