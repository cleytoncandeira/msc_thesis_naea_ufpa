import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.event_identity import resolve, year_hint


def row(i, **kw):
    return {
        "source": "table",
        "source_id": str(i),
        "document_id": str(i),
        "organization_hint": "Grupo A",
        "identity_review": "sem_codigo_padronizado",
        "farm_hint": "Fazenda 1: São Miguel",
        "date_hint": "18 a 22 de julho de 2022",
        "certificate_hint": "",
        "scope_hint": "production",
        "indicators": "5.2.1",
        "text_id": "x",
        "finding": "achado",
        "levels": "menor",
        "action_or_evidence": "ação",
        "pdf": str(i),
        "page": "1",
        **kw,
    }


class Tests(unittest.TestCase):
    def test_duplicates(self):
        events, bridge = resolve([row(1), row(2)])
        self.assertEqual(len(events), 1)
        self.assertEqual(len(bridge), 2)
        self.assertEqual(events[0]["closure"], "undetermined")
        for kw in [
            {"farm_hint": ""},
            {"organization_hint": "Grupo B"},
            {"certificate_hint": "ABC"},
            {"scope_hint": "group"},
            {"document_id": "1"},
            {"levels": "maior"},
            {"action_or_evidence": "outro"},
            {"identity_review": "conflito"},
        ]:
            self.assertEqual(len(resolve([row(1), row(2, **kw)])[0]), 2)

    def test_separate_years(self):
        events, _ = resolve([row(1), row(2, date_hint="11/07/2023")])
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["recurrence"], "review_multiple_years")
        self.assertEqual(year_hint("31/02/2023"), "")
        self.assertEqual(year_hint("2020 e 2021"), "")
