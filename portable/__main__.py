"""Open a verified offline distribution with the Python standard library."""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import webbrowser
import zipfile
from pathlib import Path, PureWindowsPath

PAGE = "outputs/observatorio/data/Observatorio_Integrado_RTRS.html"


def checked(name):
    w = PureWindowsPath(name)
    if (
        w.drive
        or w.root
        or ":" in name
        or chr(92) in name
        or any(x in ("", ".", "..") or x.rstrip(". ") != x for x in name.split("/"))
    ):
        raise ValueError("Caminho inválido no pacote")
    return name


def verify(stream, expected, dest=None):
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(chunk)
        if dest is not None:
            dest.write(chunk)
    return h.hexdigest() == expected


def deploy(archive, base):
    with zipfile.ZipFile(archive) as z:
        raw = z.read("integridade.json")
        data = json.loads(raw)
        files = data["files"]
        if PAGE not in files or len({checked(k).casefold() for k in files}) != len(
            files
        ):
            raise ValueError("Índice inválido")
        root = base / "RTRS_Brasil"
        root.mkdir(exist_ok=True, parents=True)
        edition = hashlib.sha256(raw).hexdigest()[:12]
        out = root / edition
        if out.exists():
            print("Conferindo a edição local...", flush=True)
            changed = []
            for name, h in files.items():
                p = out / name
                if not p.is_file():
                    changed.append(name)
                else:
                    with p.open("rb") as f:
                        if not verify(f, h):
                            changed.append(name)
            if not changed:
                return out / PAGE
            print(
                "Arquivos locais alterados. Preservando sua cópia e criando outra edição.",
                flush=True,
            )
            import uuid

            out = root / (edition + "-" + uuid.uuid4().hex[:6])
        size = sum(z.getinfo(x).file_size for x in files)
        if shutil.disk_usage(root).free < size + 50 * 1024**2:
            raise OSError("Libere pelo menos 1 GB de espaço.")
        with tempfile.TemporaryDirectory(dir=root) as temp:
            stage = Path(temp)
            for i, (name, sha) in enumerate(files.items(), 1):
                if i == 1 or i % 100 == 0 or i == len(files):
                    print(f"Extraindo e conferindo {i}/{len(files)}", flush=True)
                p = stage / name
                p.parent.mkdir(parents=True, exist_ok=True)
                with z.open(name) as source, p.open("xb") as dst:
                    if not verify(source, sha, dst):
                        raise ValueError("Falha de integridade em " + name)
            (stage / "integridade.json").write_bytes(raw)
            stage.rename(out)
        return out / PAGE


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--destino", type=Path, default=Path.home() / "Documents")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    page = deploy(Path(sys.argv[0]).resolve(), args.destino.resolve())
    print("Observatório pronto", page, sep="\n")
    if not args.no_browser:
        if os.name == "nt":
            os.startfile(str(page))
        else:
            webbrowser.open(page.as_uri())


if __name__ == "__main__":
    main()
