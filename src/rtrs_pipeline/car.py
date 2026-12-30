"""CAR do imóvel de cada local e confronto entre o veredito da auditoria e o satélite.

O CAR é a fotografia atual do SICAR: não há versão do ano auditado. O polígono é o que
contém a coordenada citada no relatório, que não é necessariamente a fazenda inteira.
"""

import csv
import hashlib
import json

import numpy as np

from . import declarations, geodata
from .integrity import require

WFS = "https://geoserver.car.gov.br/geoserver/sicar/ows"
# Critérios que o satélite consegue testar. `back`: anos anteriores à auditoria considerados.
RULES = {
    "4.4": dict(title="Conversão de áreas naturais", evidence="prodes", since=2017, min=6.25, unit="ha de PRODES"),
    "4.2": dict(title="Uso de fogo", evidence="fires", back=1, min=1, unit="foco(s) de calor"),
}


def path_for(folder, key):
    return folder / f"car_{key}.geojson"


def params(uf, lon, lat):
    return dict(
        service="WFS",
        version="1.0.0",
        request="GetFeature",
        typeName=f"sicar:sicar_imoveis_{uf.lower()}",
        outputFormat="application/json",
        srsName="EPSG:4674",
        maxFeatures=25,
        CQL_FILTER=f"INTERSECTS(geo_area_imovel, POINT({lon:.6f} {lat:.6f}))",
    )


def inside(x, y, shapes):
    """Quais pontos caem em algum polígono (par-ímpar, então buracos ficam de fora)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    found = np.zeros(len(x), bool)
    for rings in shapes:
        odd = np.zeros(len(x), bool)
        for ring in rings:
            a = np.asarray(ring, float)
            for (x0, y0), (x1, y1) in zip(a[:-1], a[1:]):
                if y0 != y1:
                    cross = (y0 > y) != (y1 > y)
                    odd ^= cross & (x < x0 + (y - y0) * (x1 - x0) / (y1 - y0))
        found |= odd
    return found


def choose(doc, lon, lat):
    """Entre os cadastros que contêm o ponto: o ativo de menor área, e quantos não cancelados há.

    O menor evita que um cadastro enorme sobreposto (gleba, erro) passe por fazenda.
    """
    matches = []
    for f in doc.get("features", []):
        shapes = geodata.polygons(f["geometry"])
        if inside([lon], [lat], shapes)[0]:
            matches.append((f["properties"], shapes))
    live = [m for m in matches if not str(m[0].get("status_imovel", "")).upper().startswith("CA")]
    if not live:
        return None, len(matches)
    active = [m for m in live if str(m[0].get("status_imovel", "")).upper().startswith("AT")]
    return min(active or live, key=lambda m: float(m[0].get("area") or 0)), len(live)


def bounds(shapes):
    a = np.concatenate([np.asarray(r, float) for rings in shapes for r in rings])
    return [float(v) for v in (*a.min(axis=0), *a.max(axis=0))]


def unit_id(holder, year, when, version):
    """Mesmo identificador de auditoria de corpus.units_of."""
    return hashlib.sha256(repr((holder, version, year, when)).encode()).hexdigest()


def signal(rule, year, parcels):
    """Valor observado nos imóveis citados pela auditoria; None se nenhum pode ser medido."""
    total, measured = 0.0, False
    for p in parcels:
        series = p[rule["evidence"]]
        if series is None:
            continue
        measured = True
        first = rule.get("since", year - rule.get("back", 0))
        total += sum(v for y, v in series.items() if first <= y <= year)
    return round(total, 1) if measured else None


def confront(audits, verdicts, sites_of, parcels, borrowed=frozenset()):
    """Uma linha por auditoria e critério testável.

    audits: unit -> ano; verdicts: (unit, critério) -> (declaração, fontes, motivo, trecho);
    sites_of: unit -> ids dos locais citados; parcels: id do local -> imóvel.
    borrowed: auditorias sem coordenada própria, com os locais de outra do mesmo certificado.
    """
    out = []
    for (unit, criterion), (status, sources, reason, passage) in sorted(verdicts.items()):
        rule = RULES.get(criterion)
        if rule is None or status not in declarations.STANCES or unit not in sites_of:
            continue
        year = audits[unit]
        found = {parcels[s]["code"]: parcels[s] for s in sites_of[unit] if s in parcels}
        value = signal(rule, year, found.values()) if found else None
        out.append(
            dict(
                unit=unit,
                criterion=criterion,
                year=year,
                status=status,
                location="emprestada" if unit in borrowed else "propria",
                evidence="sem_imovel" if value is None else "sinal" if value >= rule["min"] else "sem_sinal",
                value="" if value is None else value,
                sites=sorted(sites_of[unit]),
                properties=sorted(found),
                sources=sources,
                reason=reason,
                passage=passage,
            )
        )
    return out


def _rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def by_property(rows, parcels, sites):
    """Uma linha por filial: o relatório que a ampara, o veredito dele e o satélite do imóvel."""
    by_code = {p["code"]: p for p in parcels.values()}
    by_id = {s["id"]: s for s in sites}
    out = []
    for r in rows:
        rule = RULES[r["criterion"]]
        for code in r["properties"]:
            value = signal(rule, r["year"], [by_code[code]])
            here = [by_id[s] for s in r["sites"] if s in parcels and parcels[s]["code"] == code]
            out.append(
                dict(
                    group=r["group"],
                    certificate=r["certificate"],
                    report=r["sources"],
                    municipality=f"{here[0]['mun']}/{here[0]['uf']}",
                    coordinates=" | ".join(f"{s['lat']:.6f}, {s['lon']:.6f}" for s in here),
                    criterion=r["criterion"],
                    year=r["year"],
                    certificate_status=r["status"],
                    location=r["location"],
                    car=code,
                    car_created=by_code[code]["created"],
                    mapped_ha=by_code[code]["mapped_ha"],
                    value="" if value is None else value,
                    evidence="sem_dado" if value is None else "sinal" if value >= rule["min"] else "sem_sinal",
                )
            )
    return sorted(out, key=lambda x: (x["group"], x["year"], x["criterion"], x["car"]))


def page_data(rows, parcels, sites):
    """Dados da página de confronto: um caso por linha e um imóvel por código do CAR."""
    by_id = {s["id"]: s for s in sites}
    cases = [
        dict(
            {k: r[k] for k in ("group", "criterion", "year", "status", "location", "evidence", "value", "sources", "passage")},
            id=f"{r['criterion']}|{r['year']}|{' '.join(r['sites'])}|{r['sources']}",
            places=", ".join(dict.fromkeys(f"{by_id[s]['mun']}/{by_id[s]['uf']}" for s in r["sites"])),
            parcels=r["properties"],
        )
        for r in rows
    ]
    return dict(cases=cases, parcels={p["code"]: p for p in parcels.values()})


def corpus_verdicts(edition, source):
    stamp = (edition / "corpus/LATEST").read_text(encoding="utf-8").strip()
    folder = edition / "corpus" / stamp
    audits = {
        r["unit"]: int(r["year"])
        for r in _rows(folder / "audits.csv")
        if r["year"].isdigit() and r["tier"] == "comparável" and not r["duplicate_of"]
    }
    require(audits, "acervo sem auditorias comparáveis")
    verdicts = {
        (r["unit"], r["criterion"]): (r["status"], r["sources"], r["reason"], r["passage"])
        for r in _rows(folder / "matrix.csv")
        if r["criterion"] == "5.1" and r["unit"] in audits
    }
    # Para desmatamento e fogo vale o que o texto declara, não se o critério ficou demonstrado.
    for r in declarations.read(folder, declarations.pages(source)):
        verdicts[r["unit"], r["criterion"]] = (r["stance"], r["sources"], r["label"], r["text"])
    holders = {
        r["unit"]: (r["holder"], r["name"]) for r in _rows(folder / "audits.csv") if r["unit"] in audits
    }
    return audits, verdicts, holders
