import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.link_review import candidate_date, site_key


class LinkTest(unittest.TestCase):
    def test_date(self):
        raw = "04 a 142/11/2021"
        cover = "Organização Teste\n04 a 14/11/2021"
        self.assertEqual(candidate_date(raw, "Organização Teste", cover), "04 a 14/11/2021")
        self.assertFalse(candidate_date(raw, "Outra Cooperativa", cover))
        self.assertFalse(candidate_date(raw, "Organização Teste", cover+"\n04 a 12/11/2021"))

    def test_group(self):
        self.assertFalse(site_key("Fazenda 1: Alfa e Beta"))
        self.assertEqual(site_key("Fazenda 2 Exemplo"), "exemplo")
