"""Verificações de integridade sem dependências externas."""

import hashlib
import json
import re


def require(ok, detail):
    if not ok:
        raise ValueError("Integridade · " + detail)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def latest(base):
    """Edição apontada por LATEST, com o carimbo conferido contra o manifesto."""
    stamp = (base / "LATEST").read_text().strip()
    require(re.fullmatch("[a-f0-9]{16}", stamp), "versão inválida em " + base.name)
    path = base / stamp / "manifest.json"
    require(digest(path)[:16] == stamp, "manifesto alterado em " + base.name)
    return base / stamp, json.loads(path.read_bytes())


def inputs(manifest):
    """Chaves de entrada gravadas no Windows usam barra invertida."""
    return {k.replace("\\", "/"): v for k, v in manifest["inputs"].items()}


def second_read(root, synthesis, manifest):
    """Localiza a segunda leitura usada pela síntese e confere o conteúdo."""
    key = "full_review/second_read.csv"
    declared = inputs(manifest)
    if key in declared:
        path, expected = root / key, declared[key]
    else:  # síntese reconstruída offline guarda a base na própria pasta
        path = synthesis / "second_read.csv"
        expected = manifest["files"]["second_read.csv"]
    require(path.is_file(), "segunda leitura ausente")
    require(digest(path) == expected, "segunda leitura divergente")
    return path
