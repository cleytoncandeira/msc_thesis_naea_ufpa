import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.page_verify import conflicts, inspect_row, locate, markers


class Pages(unittest.TestCase):
    def test_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "renamed.pdf"
            p.write_bytes(b"abc")
            k = "sha256:" + hashlib.sha256(b"abc").hexdigest()
            self.assertEqual(locate(Path(tmp), {k, "missing"}), {k: p})

    def test_cells(self):
        with fitz.open() as doc:
            p = doc.new_page()
            p.insert_text((265, 50), "Fazenda Branca")
            p.insert_text((40, 100), "5.2.10")
            p.insert_text((120, 100), "Descricao da fazenda")
            row = {
                "indicators": "5.2.10",
                "description": "Descricao da fazenda",
                "source_boxes": json.dumps(
                    [[30, 75, 100, 125], [100, 75, 300, 125], [300, 75, 500, 125]]
                ),
            }
            self.assertTrue(markers(p, 30))
            self.assertEqual(
                inspect_row(p, p.get_pixmap(colorspace=fitz.csGRAY), row), "borda"
            )
            p.draw_rect(fitz.Rect(100, 75, 300, 125))
            pix = p.get_pixmap(colorspace=fitz.csGRAY)
            self.assertEqual(inspect_row(p, pix, row), "")
            self.assertEqual(
                inspect_row(p, pix, dict(row, indicators="5.2.1")), "codigo"
            )
            self.assertEqual(
                inspect_row(p, pix, dict(row, description="Outro texto de teste")),
                "texto",
            )

    def test_names(self):
        trace = [{"method": "finding_review", "farm_candidate": "Fazenda Dama"}]
        self.assertEqual(conflicts(trace, "Fazenda Damo"), ["Fazenda Dama"])
        self.assertEqual(conflicts(trace, "Fazenda 1: Dama"), [])
