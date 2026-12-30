import unittest

from rtrs_pipeline import declarations as d


class Conversion(unittest.TestCase):
    def label(self, text, verdict=""):
        return d.conversion(text, verdict)["label"]

    def test_denial_keeps_the_declared_cutoff(self):
        found = d.conversion("Nao houve abertura de novas areas apos maio de 2009.")
        self.assertEqual((found["label"], found["detail"]), ("nega", "desde 2008/2009"))

    def test_denial_after_the_cutoff_is_not_an_acknowledgement(self):
        self.assertEqual(self.label("Nenhuma area foi aberta apos junho de 2016."), "nega")

    def test_acknowledgement_before_and_after_2016(self):
        self.assertEqual(self.label("Houve conversao de areas entre 2009 e 2016."), "reconhece_antes")
        self.assertEqual(self.label("Ocorreu supressao apos julho de 2016."), "reconhece_depois")

    def test_undated_acknowledgement_says_nothing_about_the_cutoff(self):
        self.assertEqual(d.conversion("Houve abertura de uma area na fazenda.")["stance"], "nao_declara")

    def test_compliance_formula_is_not_a_fact(self):
        self.assertEqual(self.label("A fazenda esta em conformidade com os requisitos de expansao de soja."), "generico")

    def test_method_without_conclusion_and_recorded_nonconformity(self):
        text = "Foram apresentados mapas com imagens de satelite de 2009 e 2022."
        self.assertEqual(self.label(text), "sem_conclusao")
        self.assertEqual(self.label(text, "NC"), "nc")


class Fire(unittest.TestCase):
    def test_denial_with_its_basis(self):
        found = d.fire("Durante a visita nao foram observados vestigios de queimada.")
        self.assertEqual((found["label"], found["detail"]), ("nega", "campo"))

    def test_prohibition_alone_is_not_an_observation(self):
        self.assertEqual(d.fire("E proibido qualquer tipo de queimada, conforme placas identificadas.")["label"], "politica")

    def test_burnt_oil_is_not_fire(self):
        self.assertEqual(d.fire("O oleo queimado e armazenado em tanques.")["label"], "sem_mencao")


class Completion(unittest.TestCase):
    def test_passage_cut_by_a_page_break_is_completed_up_to_the_next_criterion(self):
        passage = "Foram apresentados mapas das propriedades com imagens de satelite."
        pages = {("a.pdf", 3): passage, ("a.pdf", 4): "Nao houve abertura de area. 4.5 A biodiversidade"}
        text = d.complete(passage, "a.pdf p. 3 ✓", "4.4", pages)
        self.assertTrue(text.endswith("Nao houve abertura de area."))


if __name__ == "__main__":
    unittest.main()
