"""Fast, synthetic regression tests; no historical files or network required."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from rtrs_pipeline.extraction_v2 import (
    candidate,
    classify_label,
    consensus,
    criterion_candidates,
    dates,
    fitz,
    merge_ocr,
    native_tokens,
    number,
    quality,
    token,
)


class ExtractionV2Tests(unittest.TestCase):
    def test_numeric_conventions(self):
        self.assertEqual(number("62.523,85"), "62523.85")
        self.assertEqual(number("62,523.85"), "62523.85")
        self.assertEqual(number("7500"), "7500")
        self.assertIsNone(number("1.234"))
        self.assertIsNone(number("99,1 a 111,2"))
        self.assertIsNone(number("-12"))

    def test_date_and_labels(self):
        self.assertEqual(dates("20/01/2020 a 19/01/2025"), ["2020-01-20", "2025-01-19"])
        self.assertEqual(dates("29/02/2023"), [])
        self.assertEqual(dates("2024-02-29"), ["2024-02-29"])
        self.assertEqual(classify_label("2.3 Data da auditoria"), "audit_date_raw")
        self.assertEqual(
            classify_label("Área de soja a ser certificada (ha):"),
            "certified_soy_area_ha",
        )
        self.assertEqual(
            classify_label("Área certificada de milho (ha)"), "certified_corn_area_ha"
        )

    def test_crop_semantics(self):
        p = {"page_number": 2}
        r = candidate(
            "certificate_code",
            "Soja: RTRS‐GC‐AGR‐CdC‐0019",
            p,
            None,
            "native",
            "test",
            "table",
        )
        self.assertEqual(r["field_name"], "certificate_code_soy")
        self.assertEqual(r["value_normalized"], "RTRS-GC-AGR-CDC-0019")
        r = candidate(
            "certified_soy_area_ha",
            "Soja: 1.949,40 ha",
            p,
            None,
            "native",
            "test",
            "table",
        )
        self.assertEqual(r["value_numeric"], "1949.4")
        self.assertIsNone(
            candidate(
                "enterprise_name",
                "Fazem parte da certificação as fazendas abaixo:",
                p,
                None,
                "native",
                "test",
                "table",
            )
        )

    def test_conflict_and_missing(self):
        p = {"page_number": 2}
        a = candidate("total_area_ha", "12,5", p, None, "native", "a", "table")
        b = candidate("total_area_ha", "15", p, None, "native", "b", "table")
        self.assertEqual(consensus([a, b])[0]["status"], "conflict")
        self.assertEqual(consensus([a])[0]["status"], "single_candidate_unvalidated")

    def test_rotation_bbox(self):
        with fitz.open() as d:
            p = d.new_page(width=300, height=200)
            p.insert_text((50, 60), "RTRS evidence words")
            p.set_rotation(90)
            w = native_tokens(p)
            self.assertTrue(w)
            self.assertTrue(all(0 <= v <= 1 for x in w for v in x["bbox_norm"]))

    def test_criterion_not_section(self):
        p = {
            "page_number": 2,
            "lines": [
                {
                    "text": "1.1 Processo de avaliação",
                    "bbox_pt": [1, 1, 100, 12],
                    "source": "native",
                }
            ],
            "tables": [],
        }
        self.assertEqual(criterion_candidates(p), [])
        p["lines"][0]["text"] = "Critério 1.1 - evidência de documentação"
        self.assertEqual(criterion_candidates(p)[0]["criterion_id"], "1.1")

    def test_mixed_does_not_duplicate(self):
        n = [
            token(
                "native" + str(i), [i * 15, 0, i * 15 + 10, 10], "native", "1", 200, 100
            )
            for i in range(8)
        ]
        o = [
            token("duplicate", [0, 0, 10, 10], "ocr", "1", 200, 100, 95),
            token("extra", [50, 50, 70, 60], "ocr", "2", 200, 100, 95),
        ]
        self.assertEqual(
            merge_ocr(n, o, [[0, 0, 200, 100]], quality(n)), "native_plus_ocr"
        )
        self.assertFalse(o[0]["selected"])
        self.assertTrue(o[1]["selected"])

    def test_pipeline_manifest_and_resume(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            pdf = root / "pdf"
            pdf.mkdir()
            out = root / "out"
            with fitz.open() as d:
                p = d.new_page()
                p.insert_text((60, 60), "Certificate code: RTRS-ABC-1234")
                p.insert_text((60, 90), "Total area (ha): 7500")
                p.insert_text((60, 120), "Criterion 1.1 - observed document")
                d.new_page()
                d.save(pdf / "a.pdf")
            (pdf / "b.pdf").write_bytes((pdf / "a.pdf").read_bytes())
            cmd = [
                sys.executable,
                str(ROOT / "src/rtrs_pipeline/extract.py"),
                "--pdf-dir",
                str(pdf),
                "--out-dir",
                str(out),
                "--ocr",
                "off",
                "--no-tables",
            ]
            subprocess.run(cmd, check=True, capture_output=True)
            x = json.loads((out / "summary.json").read_text())
            self.assertEqual(x["physical_pdfs"], 2)
            self.assertEqual(x["unique_pdf_hashes"], 1)
            self.assertEqual(x["processed_pages"], 2)
            (out / "review_decisions.csv").write_text(
                "manual decision preserved", encoding="utf-8"
            )
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(
                json.loads((out / "summary.json").read_text())["cache_hits"], 1
            )
            self.assertEqual(
                (out / "review_decisions.csv").read_text(), "manual decision preserved"
            )


if __name__ == "__main__":
    unittest.main()
