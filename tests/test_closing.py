import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline import closing as c


class ClosingTests(unittest.TestCase):
    def test_search(self):
        a, b = "abcdefghijklmnopqrstuvwxy", "z0123456789abcdefghijklmno"
        self.assertEqual(c.locate(a + b, [[a], [b]]), "continuo_2")
        self.assertEqual(c.locate(b, [[a], [b]]), "deslocado_1_2")
        self.assertEqual(c.locate(a + b, [[a], ["header" + b]]), "fragmentos")
        self.assertEqual(c.locate(b + a, [[a], [b]]), "pendente")
        self.assertEqual(c.locate("", [[a]]), "curto")

    def test_adjust(self):
        tests = [dict(p=x) for x in [0.016, 0.001, 0.011]]
        c.holm(tests)
        self.assertEqual([x["holm"] for x in tests], [0.022, 0.003, 0.022])

    def test_randomization(self):
        rows = [
            dict(ha=150, uf="UF", fire=k < 2, loss=k < 2, ibge="x") for k in range(4)
        ]
        a = c.stratify(rows, 1, "loss")
        self.assertAlmostEqual(a["p"], 1 / 3)
        self.assertEqual(a["difference_pp"], 100)
        with self.assertRaises(ValueError):
            c.stratify(rows[:2], 1, "loss")

    def test_alignment(self):
        ps = [
            dict(unit="u", criterion=k, blocks="b", year=2022, status="SE")
            for k in ("4.4", "4.5", "5.2")
        ]
        br = dict(
            points=[dict(point="p", explicit=True, uf_conflict=False)],
            observations=[
                dict(
                    year=2022, point="p", issue="", method="DMS", block="b", pdf="file"
                )
            ],
        )
        h = dict(point="p", created="2019-01-01", car="c", same_pdf="")
        e = dict(
            car_points=[h],
            annual=[
                dict(layer="CAR", id="c", year=2022, loss_ha=1, interior_ha=0, fires=1)
            ],
        )
        self.assertEqual(len(c.aligned(br, e, ps)), 1)
        h["created"] = "2022-01-01"
        self.assertEqual(c.aligned(br, e, ps), [])
        h["created"] = "2018-01-01"
        e["car_points"].append(h)
        self.assertEqual(c.aligned(br, e, ps), [])
