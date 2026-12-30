import unittest

from rtrs_pipeline import corpus


def row(block, reason="identidade", version="3.1"):
    return dict(block_id=block, pdf="a.pdf", reason=reason, version=version)


def profile(name="", code="", date=""):
    return dict(organization_candidate=name, cert_key=code, date_raw=date)


class CorpusTests(unittest.TestCase):
    def test_certificate_variants_share_holder(self):
        keys = {corpus.code_key(c) for c in ("RTRS-CUC-AGR-0047", "RTRS‐CUC‐AGR‐COC‐CR‐0047")}
        self.assertEqual(keys, {"CUC-0047"})
        self.assertNotEqual(corpus.code_key("RTRS-CUC-AGR-0048"), "CUC-0047")

    def test_name_without_code_joins_only_unique_certificate(self):
        profiles = {
            "d1#1": profile("Fazenda A Ltda", "RTRS-CUC-AGR-0001", "01/02/2020"),
            "d2#1": profile("FAZENDA A", "", "01/02/2021"),
            "d3#1": profile("Endereço, incluindo estado", "", ""),
        }
        rows = corpus.identify([row(b) for b in profiles], profiles)
        self.assertEqual([r["holder"] for r in rows], ["CUC-0001", "CUC-0001", "doc:d3"])
        self.assertEqual(rows[2]["name"], "Não identificado")

    def test_dates(self):
        self.assertEqual(corpus.dates("17 a 19/11/2021"), corpus.dates("17/11/2021 a 19/11/2021"))
        self.assertEqual(corpus.dates("03/09/2019 a 06/09/2016")[0], "")
        self.assertEqual(corpus.dates("12/10/2021 e 26/07/2022")[0], "2021")
        self.assertEqual(corpus.cover_date(("Data da Auditoria:\n20/03/2024",))[0], "2024")
        self.assertEqual(corpus.cover_date(("Data da próxima auditoria: 01/01/2025",)), ("", ""))

    def test_foreign_and_blank_blocks_stay_out(self):
        profiles = {"d1#1": profile("X"), "d2#1": profile("Y")}
        rows = corpus.identify(
            [row("d1#1", "blank"), row("d2#1", "jurisdiction_review")], profiles
        )
        self.assertEqual(corpus.units_of(rows), {})


if __name__ == "__main__":
    unittest.main()
