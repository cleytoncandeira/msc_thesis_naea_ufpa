from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.score_audit import IDS, version_hits


class Scores(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(len(set(IDS)), 108)
        self.assertEqual(len({i.rsplit(".", 1)[0] for i in IDS}), 28)

    def test_versions(self):
        self.assertEqual(list(version_hits("Milho V4.0")), [])
        self.assertEqual(list(version_hits("Soja e milho V4.0")), [])
        self.assertEqual(
            next(version_hits("Padrão RTRS de Produção de Soja Responsável V3.1"))[0],
            "3.1",
        )
