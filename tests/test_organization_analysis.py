import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.organization_analysis import period, reconcile, summarize


class OrganizationAnalysisTest(unittest.TestCase):
    def test_dates(self):
        for t in ("30 a 09/10/2024", "29/02/2023", "02/03/2020 a 03/03/2019", ""):
            self.assertEqual(period(t), "")
        self.assertEqual(period("22/05 a 01/06/2020"), "2020")
        self.assertEqual(period("04 e 05/12/2024"), "2024")

    def test_disagreement(self):
        c = {"status": "C", "register_sources": ""}
        self.assertEqual(reconcile([c, c])[0], "C")
        self.assertEqual(reconcile([c, dict(c, status="NC")])[0], "U")
        self.assertEqual(reconcile([dict(c, register_sources="link")])[0], "U")

    def test_bounds(self):
        x = summarize(["C", "NC", "SE", "U", "NA"])
        self.assertEqual((x["partial"], x["min_pct"], x["max_pct"]), (-1, 25, 50))
        self.assertEqual(summarize(["NA"])["min_pct"], "")
        self.assertEqual(summarize(["U"])["partial"], "")
        self.assertEqual(summarize(["SE"])["max_points"], -1)
