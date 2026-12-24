import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.nc_history import build, index
from rtrs_pipeline.storage import read, write


class HistoryTest(unittest.TestCase):
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            index([{"id": "a"}] * 2, "id")

    def test_preserve_grain(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def save(name, rows):
                path = root / (name + ".csv")
                path.parent.mkdir(exist_ok=True)
                write(path, rows, list(rows[0]))

            blocks = [{"block_id": f"{d}#1", "pdf": d} for d in "ab"]
            save("registry", blocks)
            save("without_block", [{"document_id": "c", "pdf": "c"}])
            save("audit_identity/identity", [dict(x, date="2022") for x in blocks])
            regs = [
                {
                    "register_id": d + ":1:1:1",
                    "pdf": d,
                    "page": "1",
                    "preceding_block_hint": d + "#1",
                    "description": "Mesma redação",
                    "scope_hint": "production",
                    "farm_heading_hint": "A",
                    "level_terms": "menor",
                    "indicators": "5.2.1",
                    "action_or_evidence": "",
                }
                for d in "ab"
            ]
            save("audit_registers/register_rows", regs)
            save(
                "audit_events/candidates",
                [
                    dict(
                        blocks[0],
                        candidate_id="one",
                        marker_page="1",
                        indicators="5.2.1",
                        segment="NC",
                        farm_hints="",
                        signal="label_only",
                        group_standard_hint="False",
                    )
                ],
            )
            save(
                "audit_events/indicators",
                [
                    {
                        "candidate_id": "one",
                        "indicator": "5.2.1",
                        "explicit_levels": "maior",
                    }
                ],
            )
            save(
                "results",
                [
                    dict(
                        blocks[0],
                        criterion_id="5.2",
                        marker_page="1",
                        possible_blank="False",
                        passage="Sem NC.",
                    )
                ],
            )
            out = build(root)
            self.assertEqual(len(read(out / "coverage.csv")), 3)
            self.assertEqual(len(read(out / "sources.csv")), 3)
            self.assertEqual(
                [x["check"] for x in read(out / "links.csv")], ["level_conflict"]
            )
            self.assertEqual(read(out / "repetitions.csv")[0]["documents"], "2")
            regs[0]["preceding_block_hint"] = "b#1"
            save("audit_registers/register_rows", regs)
            with self.assertRaises(ValueError):
                build(root)

    def test_dashboard_escapes_document_text(self):
        from rtrs_pipeline.nc_dashboard import render

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write(
                root / "events.csv",
                [{"event_id": "a", "source_count": "1", "finding": "</script>"}],
                ["event_id", "source_count", "finding"],
            )
            write(
                root / "event_sources.csv",
                [{"event_id": "a", "source_id": "b"}],
                ["event_id", "source_id"],
            )
            write(
                root / "sources.csv",
                [{"source": "table", "source_id": "b"}],
                [
                    "source",
                    "source_id",
                    "pdf",
                    "page",
                    "finding",
                    "action_or_evidence",
                    "identity_review",
                    "block_hint",
                ],
            )
            render(root)
            html = (root / "Observatorio_NC_RTRS.html").read_text(encoding="utf8")
            self.assertIn(r"\u003c/script>", html)
            self.assertNotIn("__EVENTS__", html)

    def test_breaks(self):
        from rtrs_pipeline.continuity import check

        a = {
            "register_id": "doc:2:1:3",
            "pdf": "x",
            "scope_hint": "production",
            "preceding_block_hint": "doc#1",
            "farm_heading_hint": "Fazenda A",
            "table": "1",
            "row": "3",
            "page": "2",
            "flags": "table_edge",
            "indicators": "2.1.1",
            "source_boxes": "[[0,0,12,1],[12,0,20,1],[20,0,30,1]]",
        }
        b = dict(
            a,
            page="3",
            row="1",
            register_id="doc:3:1:1",
            farm_heading_hint="",
            indicators="3.1.1",
        )
        self.assertEqual(check(a, [b]), "continuidade_candidata")
        for change in [
            {"pdf": "y"},
            {"scope_hint": "group"},
            {"preceding_block_hint": "b"},
            {"page": "4"},
            {"indicators": "1.1.1"},
            {"farm_heading_hint": "Fazenda B"},
            {"source_boxes": "[]"},
        ]:
            self.assertNotEqual(check(a, [dict(b, **change)]), "continuidade_candidata")
        self.assertNotEqual(check(dict(a, flags=""), [b]), "continuidade_candidata")
