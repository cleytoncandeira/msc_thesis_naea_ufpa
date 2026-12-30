import hashlib
import json
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portable.__main__ import checked, deploy, PAGE


class PortableTests(unittest.TestCase):
    def test_paths(self):
        for path in ("../out", "/file", "D:/file", "a/../file", "a:b", "a\\b"):
            with self.assertRaises(ValueError):
                checked(path)

    def test_atomic(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            pack = base / "pack.zip"

            def create(data):
                with zipfile.ZipFile(pack, "w") as z:
                    z.writestr(PAGE, data)
                    z.writestr(
                        "integridade.json",
                        json.dumps(
                            {"files": {PAGE: hashlib.sha256(b"ok").hexdigest()}}
                        ),
                    )

            create(b"no")
            with self.assertRaises(ValueError):
                deploy(pack, base)
            create(b"ok")
            p = deploy(pack, base)
            self.assertEqual(p, deploy(pack, base))
            p.write_bytes(b"mine")
            self.assertNotEqual(deploy(pack, base), p)
            self.assertEqual(p.read_bytes(), b"mine")
