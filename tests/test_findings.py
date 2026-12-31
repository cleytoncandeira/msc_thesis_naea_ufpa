import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline import datalake, findings, integrity
from rtrs_pipeline.domain import codes
from rtrs_pipeline.storage import read

RULES = read(findings.GROUPS)


def data(texts=("igual", "igual")):
    units = [
        dict(unit=u, name=n, year="2023", version="4.0")
        for u, n in (("a", "Grupo Amaggi I"), ("b", "Agropecuaria Maggi Ltda"))
    ]
    matrix, second = [], []
    for u, text in zip(("a", "b"), texts, strict=True):
        for k in codes:
            state = "C" if k == "1.1" else "NC" if k == "5.5" else "SE"
            passage = "Não há indícios de trabalho forçado." if k == "2.1" else text
            matrix.append(dict(unit=u, criterion=k, status=state))
            second.append(
                dict(unit=u, criterion=k, revised=state, passage=passage,
                     name="n", year="2023", reason="", sources="")
            )
    history = [
        dict(event_id=e, finding="Sem registro", candidate_site="", sources="a.pdf p. 1")
        for e in "xy"
    ]
    links = [
        dict(event_id=e, scope="production", stratum="base", observation="a", indicators="5.5.1")
        for e in "xy"
    ]
    return dict(synthesis="s", matrix=matrix, second=second, units=units,
                links=links, history=history, blind=[dict(label="")])


class Findings(unittest.TestCase):
    def test_se_is_coverage_not_penalty(self):
        summary, tables = findings.compute(data(("um", "outro")), RULES)
        self.assertEqual(summary["observed_balance"], 0)
        self.assertEqual(summary["coverage_pct"], 7.14)
        scores = [r["score"] for r in tables["sensitivity"][:3]]
        self.assertEqual(scores, [0, 0, -92.86])

    def test_duplicates_and_groups(self):
        d = data()
        d["links"] = []
        summary, tables = findings.compute(d, RULES)
        self.assertEqual(summary["audits_unique"], 1)
        self.assertEqual([g["group"] for g in tables["groups"]], ["Amaggi"])

    def test_different_registers_are_not_duplicates(self):
        summary, _ = findings.compute(data(), RULES)
        self.assertEqual(summary["audits_unique"], 2)

    def test_truncated_register_is_still_the_same(self):
        self.assertTrue(findings.same_registers({"horas"}, {"horasextras", "epi"}))
        self.assertFalse(findings.same_registers({"agua"}, {"horasextras"}))
        self.assertFalse(findings.same_registers(set(), {"horasextras"}))

    def test_copy_across_pdfs_counts_once(self):
        d = data()
        self.assertEqual(findings.compute(d, RULES)[0]["events_distinct"], 2)
        d["history"][1]["sources"] = "b.pdf p. 1"
        self.assertEqual(findings.compute(d, RULES)[0]["events_distinct"], 1)

    def test_favorable_se_is_not_promoted(self):
        summary, tables = findings.compute(data(("um", "outro")), RULES)
        self.assertEqual(summary["se_favorable"], 2)
        self.assertEqual(summary["states"]["C"], 2)

    def test_unmeasured_accuracy_is_reported(self):
        _, tables = findings.compute(data(), RULES)
        self.assertEqual(tables["checks"][-1]["status"], "nao_medido")

    def test_divergence_stops(self):
        d = data()
        d["second"][0]["revised"] = "NA"
        with self.assertRaises(ValueError):
            findings.compute(d, RULES)


class Sources(unittest.TestCase):
    def test_second_read_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "full_review").mkdir()
            local = root / "second_read.csv"
            old = root / "full_review/second_read.csv"
            local.write_text("novo")
            old.write_text("antigo")
            rebuilt = dict(inputs={}, files={"second_read.csv": integrity.digest(local)})
            self.assertEqual(integrity.second_read(root, root, rebuilt), local)
            windows = dict(inputs={"full_review\\second_read.csv": integrity.digest(old)})
            self.assertEqual(integrity.second_read(root, root, windows), old)
            old.write_text("alterado")
            with self.assertRaises(ValueError):
                integrity.second_read(root, root, windows)

    def test_catalog_detects_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "data/external_data/audit_reports"
            folder.mkdir(parents=True)
            (folder / "a.pdf").write_bytes(b"1")
            (folder / "b.pdf").write_bytes(b"1")
            rows = datalake.catalog(root)
            self.assertTrue(rows[1]["duplicate_of"].endswith("a.pdf"))
            self.assertEqual(datalake.verify(root), 2)
            (folder / "b.pdf").write_bytes(b"2")
            with self.assertRaises(ValueError):
                datalake.verify(root)


if __name__ == "__main__":
    unittest.main()
