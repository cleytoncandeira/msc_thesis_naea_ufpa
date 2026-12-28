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
                "message": {"content": json.dumps({"status": "SE", "trecho": 1})}
            }
            for _ in range(2):
                infer(Path(tmp) / "out", "test", "m", p, a)
            self.assertEqual(chat.call_count, 2)
            self.assertEqual(a["model_result"], "SE")

    @patch("rtrs_pipeline.second_read.http.client.HTTPConnection")
    def test_stream(self, conn):
        from rtrs_pipeline.second_read import chat

        res = conn.return_value.getresponse.return_value
        res.status = 200
        res.__iter__.return_value = [
            b'{"message":{"content":"a"}}',
            b'{"message":{"content":"b"},"done":true}',
        ]
        self.assertEqual(chat({}, 30)["message"]["content"], "ab")
        conn.return_value.close.assert_called_once()
        res.__iter__.return_value = [b'{"message":{"content":"a"}}']
        with self.assertRaises(ConnectionError):
            chat({})

    @patch("rtrs_pipeline.second_read.chat")
    def test_pause_resume(self, chat):
        from rtrs_pipeline.second_read import run_queue
        from rtrs_pipeline.storage import read

        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "full_review"
            out.mkdir()
            rows = [
                {
                    "year": "2023",
                    "criterion": str(i),
                    "model_result": "",
                    "model_reason": "",
                    "quote": "",
                }
                for i in range(3)
            ]
            jobs = [
                ({"passage": "Texto longo de teste " + str(i)}, r)
                for i, r in enumerate(rows)
            ]

            def reply(i):
                return {
                    "message": {
                        "content": json.dumps(
                            {
                                "status": "SE",
                                "trecho": 1,
                            }
                        )
                    }
                }

            chat.side_effect = [reply(0), TimeoutError(), reply(1), reply(2)]
            with self.assertRaises(SystemExit):
                run_queue(out, "model", "digest", jobs, rows, 30)
            self.assertEqual(chat.call_count, 2)
            self.assertEqual(
                [r["model_result"] for r in read(out / "second_read.partial.csv")],
                ["SE", "", ""],
            )
            run_queue(out, "model", "digest", jobs, rows, 30)
            self.assertEqual(chat.call_count, 4)
            self.assertTrue(all(r["model_result"] == "SE" for r in rows))

    def test_index_selection(self):
        from rtrs_pipeline.second_read import compact_request, decode_selection

        request, parts = compact_request(
            "qwen3:8b",
            {"passage": "Um relato longo de teste. Outro relato da auditoria."},
        )
        self.assertEqual(request["format"]["properties"]["trecho"]["enum"], [1, 2])
        self.assertEqual(
            decode_selection({"trecho": 2, "status": "SE"}, parts)["quote"],
            "Outro relato da auditoria.",
        )
        for value in [0, 3, True, "2"]:
            with self.assertRaises(ValueError):
                decode_selection({"status": "C", "trecho": value}, parts)

    @patch(
        "rtrs_pipeline.second_read.chat", side_effect=ValueError("limite de geração")
    )
    def test_rejected_panel(self, chat):
        from rtrs_pipeline.second_read import render, run_queue

        with TemporaryDirectory() as t:
            out = Path(t)
            rows = [
                {
                    "year": "2024",
                    "criterion": str(i),
                    "quote": "",
                    "model_reason": "",
                    "model_result": "",
                }
                for i in range(5)
            ]
            jobs = [({"passage": "Texto longo de teste."}, r) for r in rows]
            panel = out / "partial.html"
            with self.assertRaises(SystemExit):
                run_queue(
                    out, "q", "digest", jobs, rows, 30, lambda: render(panel, [], rows)
                )
            self.assertEqual(
                panel.read_text(encoding="utf8").count("limite de geração"), 5
            )
