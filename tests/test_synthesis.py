import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.evidence_rules import (
    audit_type,
    pattern,
    reason,
    reference,
    scan,
    signal,
)
from rtrs_pipeline.page_verify import compact
from rtrs_pipeline.synthesis import check_scores, evaluation


class SynthesisTests(unittest.TestCase):
    def test_kind(self):
        for title, label in [
            ("Tipo de auditoria Principal Vigilância Re-certificação", "indefinido"),
            ("Resultados da auditoria inicial", "inicial"),
            (
                "Resultados da auditoria inicial. Data da auditoria de vigilância",
                "conflito",
            ),
            ("Data prevista da próxima auditoria de vigilância", "indefinido"),
        ]:
            self.assertEqual(audit_type([title], 1, 1)[0], label)

    def test_word(self):
        self.assertFalse(pattern("fauna|caca").search("comunicacao"))
        self.assertTrue(pattern("caca").search("placas de caca"))
        self.assertEqual(signal("Não foi evidenciada a prática da caça"), "contexto")
        self.assertEqual(signal("Não apresentou registro de fornecimento"), "ressalva")
        self.assertEqual(signal("Não houve não conformidade"), "sem_achado")

    def test_cross(self):
        text = "Evidenciado fornecimento de EPI."
        other = "Não apresentou registro de fornecimento de EPI."
        block = {
            k: {"passage": s, "marker_page": "1"}
            for k, s in [("2.3", text), ("5.5", other), ("1.1", text)]
        }
        bank = {pattern("epi"): [("2.3.4", "epi", "EPI?", pattern("fornecimento"))]}
        *_, d, c, t = next(scan(block, [compact(text + other)], bank))
        self.assertEqual((len(d), len(c), t), (1, 1, True))
        self.assertFalse(next(scan(block, [compact(text)], bank))[-1])

    def test_peer(self):
        a = {
            "kind": "inicial",
            "version": "4.0",
            "unit": "A",
            "org_key": "a",
            "certificate": "123",
            "pdfs": "a.pdf",
            "direct": 15,
            "verified": 28,
            "located": 16,
        }
        b = {**a, "unit": "B", "org_key": "b", "certificate": "456", "pdfs": "b.pdf"}
        for key in [
            "kind",
            "version",
            "unit",
            "org_key",
            "certificate",
            "pdfs",
            "verified",
        ]:
            suspect = {
                **b,
                key: "outra" if key in ("kind", "version", "verified") else a[key],
            }
            self.assertEqual(reference(a, [a, suspect]), (None, 0))
        self.assertEqual(reference(a, [a, b]), (b, 1))

    def test_missing(self):
        row = {
            "revised": "SE",
            "basis": "",
            "sources": "p. 1 ✓",
            "passage": "Sem informação",
        }
        m = {"located": 0, "tension": 0, "direct": 0}
        self.assertEqual(reason(row, m), "sem_pista_localizada")
        self.assertEqual(reason({**row, "sources": "?"}, m), "verificacao_tecnica")
        self.assertEqual(reason(row, {**m, "located": 1}), "somente_cruzada")

    def test_reference(self):
        pred = {"a": "SE", "b": "C", "c": "NC", "d": "NA"}
        refs = [
            {"item": k, "label": v, "reviewer": "A", "basis": "test"}
            for k, v in pred.items()
        ]
        self.assertEqual(evaluation(pred, refs)["kappa"], 1)
        refs[0]["label"] = ""
        with self.assertRaises(ValueError):
            evaluation(pred, refs)
        with self.assertRaises(ValueError):
            check_scores([{"revised": "SE", "criterion": "1.1", "year": "2020"}], [])
