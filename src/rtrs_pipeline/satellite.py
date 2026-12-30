"""Análises orbitais já calculadas (Sentinel-2), preservadas em um retrato verificável.

Os resultados vieram das etapas orbitais anteriores e hoje só existem dentro do painel
antigo. Aqui são extraídos para uma pasta própria, sem recálculo.
"""

import json

from .integrity import digest, require


def extract(page):
    text = page.read_text(encoding="utf-8")
    mark = "const D="
    require(mark in text, "painel antigo sem dados")
    data, _ = json.JSONDecoder().raw_decode(text, text.index(mark) + len(mark))
    require(data.get("orbit") and data.get("longitudinal"), "painel antigo sem análises orbitais")
    o, series = data["orbit"], data["longitudinal"]
    # Sai do retrato tudo que identifica o imóvel ou o relatório (CAR, nomes, PDFs).
    return {
        "parcels": [
            {k: p[k] for k in ("uid", "place", "area_ha", "dnbr", "status")} for p in o["parcels"]
        ],
        "observations": o["observations"],
        "images": o["images"],
        "annual": o["annual"],
        "monthly": series["monthly"],
        "checks": series["checks"],
        "photos": series["photos"],
    }


def load(dest):
    folder = dest / "orbital_snapshot"
    path, stamp = folder / "data.json", folder / "manifest.json"
    if not path.exists():
        page = dest.parent / "Observatorio_RTRS.html"
        if not page.is_file():
            return None
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(extract(page), ensure_ascii=False), encoding="utf-8")
        record = {"source": page.name, "source_sha256": digest(page), "sha256": digest(path)}
        stamp.write_text(json.dumps(record, indent=1), encoding="utf-8")
    record = json.loads(stamp.read_bytes())
    require(digest(path) == record["sha256"], "retrato orbital alterado")
    return dict(json.loads(path.read_bytes()), source_sha256=record["source_sha256"])
