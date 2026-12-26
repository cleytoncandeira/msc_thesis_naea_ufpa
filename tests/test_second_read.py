import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.second_read import infer, specific


class TestRead(unittest.TestCase):
    def test_context(self):
        self.assertFalse(specific("5.10", "Vizinhos com o mesmo sistema"))
        self.assertTrue(
            specific(
                "5.10",
                "Áreas vizinhas. A distância mínima para aplicação é respeitada.",
            )
        )
        self.assertFalse(specific("5.11", "Sementes de fontes conhecidas"))
        self.assertFalse(
            specific(
                "5.10",
                "Vizinhos com NC. A distância mínima para aplicação é respeitada.",
            )
        )

    @patch("rtrs_pipeline.second_read.chat")
    def test_cache(self, chat):
        p = {"passage": "Este é um trecho documentado."}
        with TemporaryDirectory() as tmp:
            a = {}
            chat.return_value = {
                "message": {
                    "content": json.dumps(
                        {
                            "status": "C",
                            "quote": "citação ausente da página",
                            "reason": "x",
                        }
                    )
                }
            }
            infer(Path(tmp) / "out", "test", "m", p, a)
            self.assertEqual(a["model_result"], "revisar")
            chat.return_value = {
                "message": {
                    "content": json.dumps(
                        {"status": "SE", "quote": p["passage"], "reason": "x"}
                    )
                }
            }
            for _ in range(2):
                infer(Path(tmp) / "out", "test", "m", p, a)
            self.assertEqual(chat.call_count, 2)
            self.assertEqual(a["model_result"], "SE")
