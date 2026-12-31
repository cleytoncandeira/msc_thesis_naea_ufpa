import unittest

from rtrs_pipeline import car, corpus


class FieldTest(unittest.TestCase):
    def read(self, text, **row):
        r = dict(block_id="d#1", version="mixed", year="", days="", date_rule="")
        r.update(row)
        corpus.section_field([r], {"d#1": corpus.norm(text)})
        return r["version"], r["year"]

    def test_date_and_standard_written_in_the_report(self):
        text = "Data da auditoria (período) de 21/07 a 27/07/2023. Produção de Soja Responsável V 4.0"
        self.assertEqual(self.read(text), ("4.0", "2023"))

    def test_maize_standard_is_not_the_soy_one(self):
        text = "Produção de Milho Responsável V1.0 e Produção de Soja Responsável Versão 3.1"
        self.assertEqual(self.read(text)[0], "3.1")

    def test_reversed_interval_keeps_the_start(self):
        self.assertEqual(self.read("Datas de auditoria: 03/09/2019 a 06/09/2016")[1], "2019")

    def test_spanish_date_and_template_with_two_versions(self):
        text = "Fecha auditoria: 21 al 25 de mayo de 2018"
        self.assertEqual(self.read(text)[1], "2018")
        both = "Producao de soja responsavel v3.1 ... responsavel versao 4.0"
        self.assertEqual(self.read(both)[0], "4.0")
        old = "soja responsavel v2.0 e soja responsavel v3.0"
        self.assertEqual(self.read(old)[0], "mixed")

    def test_old_audit_does_not_inherit_a_later_standard(self):
        r = dict(block_id="d#1", version="2.0", year="2016", days="", date_rule="")
        corpus.section_field([r], {"d#1": ""}, {"d": "soja responsavel versao 3.1"})
        self.assertEqual(r["version"], "2.0")

    def test_group_verdict_is_repeated_in_each_property(self):
        parcels = {
            s: dict(code=s, created="2016-01-01", mapped_ha=500.0, prodes={2019: ha}, fires={})
            for s, ha in (("a", 4.0), ("b", 9.0))
        }
        row = dict(criterion="4.4", year=2020, status="C", location="propria", sources="x", properties=["a", "b"],
            group="G", certificate="C", sites=["a", "b"])
        sites = [dict(id=s, mun="M", uf="MT", lat=-12.0, lon=-55.0) for s in "ab"]
        out = car.by_property([row], parcels, sites)
        self.assertEqual([r["report"] for r in out], ["x", "x"])
        self.assertEqual([r["evidence"] for r in out], ["sem_sinal", "sinal"])


if __name__ == "__main__":
    unittest.main()
