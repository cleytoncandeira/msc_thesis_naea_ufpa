import unittest

from rtrs_pipeline import study


class StudyTest(unittest.TestCase):
    def test_kappa_of_full_and_chance_agreement(self):
        self.assertEqual(study.kappa(["a", "b"], ["a", "b"]), 1.0)
        self.assertEqual(study.kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]), 0.0)
        self.assertIsNone(study.kappa([], []))

    def test_agreement_compares_each_reader_with_the_program(self):
        sample = [dict(id="1", tema="desmatamento", classe="nega"), dict(id="2", tema="desmatamento", classe="nc")]
        out = study.agreement(sample, {"ana": {"1": "nega", "2": "nega"}})
        self.assertEqual([(r["par"], r["concordancia_pct"]) for r in out], [("ana x programa", 50.0)])

    def test_clearing_below_the_minimum_area_is_not_a_signal(self):
        unit = dict(unit="u", certificate="c", year=2020, car="X", area_check="confere", coordinates="1",
                    verdict_4_4="nega", verdict_4_2="nega", satellite_4_4=2.0, satellite_4_2=1)
        rows = study.results([], [], [unit])
        found = {(r["tema"], r["unidade"]): (r["sinal"], r["sem_sinal"]) for r in rows}
        self.assertEqual(found["desmatamento", "filial"], (0, 1))
        self.assertEqual(found["fogo", "imóvel × ano, área compatível"], (1, 0))


if __name__ == "__main__":
    unittest.main()
