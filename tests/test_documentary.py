import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.documentary import decide


class TestDocumentary(unittest.TestCase):
    def test_class(self):
        for text, expected in [
            ("Contrato assinado e treinamento", "C"),
            ("Não há um contrato assinado e treinamento", "SE"),
            ("Não-conformidade no indicador 2.2.1", "NC"),
            ("Não houve não conformidade no indicador 2.2.1", "SE"),
            ("Não aplicável, agricultura familiar", "NA"),
            ("NC no indicador 2.3.1", "SE"),
            ("Treinamento", "SE"),
        ]:
            self.assertEqual(decide("2.2", text)[0], expected)
