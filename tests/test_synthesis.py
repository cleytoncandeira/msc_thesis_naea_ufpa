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


class BaselineTests(unittest.TestCase):
    def test_pilot_recovery(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from rtrs_pipeline.synthesis import baseline, needs_rebuild

        row = {"year": "2024", "criterion": "1.1", "status": "SE", "revised": "NC"}
        for missing in (
            {"second_read.csv"},
            {"second_scores.csv"},
            {"second_read.csv", "second_scores.csv"},
            set(),
        ):
            with self.subTest(missing=missing), TemporaryDirectory() as tmp:
                out = Path(tmp)
                stage = out / "stage"
                stage.mkdir()
                pilot = out / "second_read.partial.csv"
                pilot.write_bytes(b"piloto")
                with (
                    patch(
                        "rtrs_pipeline.second_read.prepare", return_value=([row], {})
                    ) as prepare,
                    patch("rtrs_pipeline.second_read.api", side_effect=AssertionError),
                    patch("rtrs_pipeline.second_read.chat", side_effect=AssertionError),
                ):
                    baseline(out, out, None, True)
                    prepare.reset_mock()
                    for name in missing:
                        (out / name).unlink()
                    before = {p.name: p.read_bytes() for p in out.glob("*.csv")}
                    rebuild = needs_rebuild(out)
                    self.assertEqual(rebuild, bool(missing))
                    self.assertEqual(baseline(out, stage, None, rebuild), [row])
                    self.assertEqual(prepare.call_count, int(bool(missing)))
                    self.assertEqual(
                        before, {p.name: p.read_bytes() for p in out.glob("*.csv")}
                    )

    def test_missing_source_message(self):
        from tempfile import TemporaryDirectory

        from rtrs_pipeline.synthesis import sources

        with (
            TemporaryDirectory() as tmp,
            self.assertRaisesRegex(SystemExit, "documentary.csv"),
        ):
            sources(Path(tmp) / "full_review", True)
