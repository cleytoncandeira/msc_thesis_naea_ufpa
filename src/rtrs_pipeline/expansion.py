"""Local, descriptive municipal and spatial panels. Never writes to the score matrix."""

import json
from collections import defaultdict
from statistics import median

from .agents import latest
from .storage import read, write
from .synthesis import digest, require


def val(x):
    return None if x is None or x == "" else float(x)


def mid(xs):
    a = [x for x in xs if x is not None]
    return round(median(a), 5) if a else None


def unique(rows, keys):
    result = {tuple(r[k] for k in keys): r for r in rows}
    require(len(result) == len(rows), "chave repetida")
    return result


def coverage(rows):
    return dict(
        n=len(rows),
        valid=sum(r["ndvi_early"] is not None for r in rows),
        municipalities=len({r["ibge"] for r in rows}),
        covered=len({r["ibge"] for r in rows if r["ndvi_early"] is not None}),
        small=sum(r["pixels"] < 3 for r in rows),
        water=sum(r["ndti_early"] is not None for r in rows),
    )


def produce(root):
    d = root / "expansion"
    b, _ = latest(root / "national")
    e, _ = latest(b / "landscape")
    c, _ = latest(root / "closing")
    require(
        (d / "source.txt").read_text().split() == [b.name, e.name],
        "origens geográficas divergentes",
    )
    paths = [
        d / k
        for k in (
            "climate.csv",
            "mapbiomas.csv",
            "water_loss.csv",
            "spectral.csv",
            "first.csv",
            "second.csv",
            "outer.npz",
            "inner.npz",
            "third.npz",
            "third.csv",
        )
    ] + [
        b / "points.csv",
        b / "annual.csv",
        e / "annual.csv",
        c / "car.csv",
        c / "vinculos.csv",
    ]
    manifest = {p.relative_to(root).as_posix(): digest(p) for p in paths}
    lock = d / "inputs.json"
    if lock.exists():
        require(
            json.loads(lock.read_text()) == manifest, "insumos geográficos divergentes"
        )
    pts = {p["point"]: p for p in read(b / "points.csv")}
    cars = {p["car"]: p for p in read(c / "car.csv")}
    place = {
        p["ibge"]: dict(ibge=p["ibge"], name=p["municipality"], uf=p["uf"])
        for p in pts.values()
    }
    require(all(x["ibge"] in place for x in cars.values()), "CAR sem município")
    xy = {**pts, **cars}

    def save(f, rows):
        write(d / f, rows, rows[0].keys())

    spec = unique(read(d / "spectral.csv"), ["id"])
    require(
        set(i for (i,) in spec) == set(xy) | {"ring_" + p for p in pts}, "faltam zonas"
    )
    areas = []
    for (k,), r in spec.items():
        x = xy[k.removeprefix("ring_")]
        zone = "CAR" if k in cars else "anel" if k.startswith("ring_") else "ponto"
        areas.append(
            dict(
                **place[x["ibge"]],
                zone=zone,
                id=k,
                **{a: val(v) for a, v in r.items() if a != "id"},
            )
        )
    save("zonas.csv", areas)
    climate = {r["point"]: r for r in read(d / "climate.csv")}
    rain = defaultdict(list)
    pt_year = []
    for r in read(b / "annual.csv"):
        point = r["point"]
        code = pts[point]["ibge"]
        base = float(climate[point]["mean"])
        require(base > 0, "normal nula")
        delta = round(100 * (float(r["rain_mm"]) / base - 1), 3)
        rain[code, r["year"]].append(delta)
        pt_year.append(dict(**place[code], **r, normal=base, delta_pct=delta))
    require(len(unique(pt_year, ["point", "year"])) == 9 * len(pts), "painel de chuva")
    save("chuva.csv", pt_year)
    info = unique(read(d / "mapbiomas.csv"), ["ibge", "year"])
    zones = defaultdict(list)
    for a in areas:
        zones[a["ibge"], a["zone"]].append(a)
    table = []
    for (code, y), vs in sorted(rain.items()):
        mb = info[code, y]
        row = dict(
            **place[code],
            year=int(y),
            rain_pct=mid(vs),
            points=len(vs),
            cars=len(zones[code, "CAR"]),
        )
        row.update({k: val(v) for k, v in mb.items() if k not in ("year", "ibge")})
        table.append(row)
    save("municipios.csv", table)
    prox = unique(read(d / "water_loss.csv"), ["id", "year"])
    align = {(r["car"], r["year"]) for r in read(c / "vinculos.csv")}
    links = []
    for r in read(e / "annual.csv"):
        k, y = r["id"], r["year"]
        if k not in xy:
            continue
        z = prox.get((k, y))
        require(float(r["loss_ha"]) <= 0 or z is not None, "perda sem rastreio")
        links.append(
            dict(
                **place[xy[k]["ibge"]],
                zone=r["layer"],
                id=k,
                year=y,
                loss_ha=r["loss_ha"],
                fires=r["fires"],
                near100=z["near100"] if z else None,
                audit_candidate=int((k, y) in align),
            )
        )
    require(len(unique(links, ["id", "year"])) == len(xy) * 9, "painel PRODES")
    save("proximidade.csv", links)
    near = {
        zone: len({r["id"] for r in links if r["zone"] == zone and r["near100"] == "1"})
        for zone in ["CAR", "1 km"]
    }
    comparisons = []
    for p, v in pts.items():
        a = spec[p,]
        r = spec["ring_" + p,]
        for phase in ["early", "late"]:
            x, y = val(a["ndvi_" + phase]), val(r["ndvi_" + phase])
            comparisons.append(
                dict(
                    **place[v["ibge"]],
                    point=p,
                    phase=phase,
                    ndvi=x,
                    reference=y,
                    difference=None if x is None or y is None else round(x - y, 5),
                )
            )
    save("contrastes.csv", comparisons)
    annual = []
    for y in range(2017, 2026):
        t = [p for p in table if p["year"] == y]
        annual.append(
            dict(
                year=y,
                municipalities=len(t),
                rain_pct=mid(x["rain_pct"] for x in t),
                **{
                    key: round(sum(x[key] for x in t if x[key] is not None), 2)
                    if any(x[key] is not None for x in t)
                    else None
                    for key in [
                        "burned",
                        "high",
                        "soy_burned",
                        "primary_loss",
                        "secondary_loss",
                        "regrowth",
                        "irrigated",
                    ]
                },
            )
        )
    save("anual.csv", annual)
    summary = dict(
        coverage={
            k: coverage([a for a in areas if a["zone"] == k])
            for k in ["ponto", "CAR", "anel"]
        },
        near=near,
        annual=annual,
        comparisons=sum(
            x["difference"] is not None and x["phase"] == "early" for x in comparisons
        ),
        median_gap=mid(x["difference"] for x in comparisons if x["phase"] == "early"),
    )
    (d / "summary.json").write_text(json.dumps(summary, indent=2))
    lock.write_text(json.dumps(manifest, indent=2))
    return dict(**summary, table=table, areas=areas)
