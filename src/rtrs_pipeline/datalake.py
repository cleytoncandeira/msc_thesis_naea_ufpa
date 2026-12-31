"""Catálogo das fontes externas: o que existe, com qual conteúdo e onde.

As fontes não entram no Git. O catálogo com hashes entra, e permite provar que
uma reconstrução usou exatamente os mesmos arquivos.
"""

from .integrity import digest, require
from .storage import read, write

# camada -> (pasta relativa à raiz, padrão)
LAYERS = {
    "audit_reports": ("data/external_data/audit_reports", "*.pdf"),
    "geodata": ("outputs/observatorio/territory_sources", "*"),
}
CATALOG = "data/catalog/raw_manifest.csv"
KEYS = ["layer", "path", "bytes", "sha256", "duplicate_of"]


def scan(root):
    rows = []
    for layer, (folder, pattern) in LAYERS.items():
        first = {}
        for p in sorted((root / folder).glob(pattern), key=lambda p: p.name):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            sha = digest(p)
            rows.append(
                dict(
                    layer=layer,
                    path=rel,
                    bytes=str(p.stat().st_size),
                    sha256=sha,
                    duplicate_of=first.get(sha, ""),
                )
            )
            first.setdefault(sha, rel)
    return rows


def catalog(root):
    rows = scan(root)
    require(rows, "nenhuma fonte externa encontrada")
    path = root / CATALOG
    path.parent.mkdir(parents=True, exist_ok=True)
    write(path, rows, KEYS)
    return rows


def verify(root):
    """Compara o disco com o catálogo. Qualquer diferença interrompe."""
    path = root / CATALOG
    require(path.is_file(), "catálogo ausente, execute --catalog-data")
    known = {r["path"]: r["sha256"] for r in read(path)}
    found = {r["path"]: r["sha256"] for r in scan(root)}
    diff = sorted(
        k for k in known.keys() | found.keys() if known.get(k) != found.get(k)
    )
    require(not diff, f"{len(diff)} arquivos divergem do catálogo, ex. {diff[:3]}")
    return len(found)
