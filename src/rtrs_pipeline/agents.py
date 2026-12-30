"""Offline team. Messages carry aggregates and source keys, never full reports."""

import json
import os
import re
import sqlite3
import uuid
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from . import local_team
from .domain import codes
from .storage import read, write
from .synthesis import digest, require


def encode(x):
    return json.dumps(
        x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def key(x):
    return sha256(encode(x).encode()).hexdigest()


def latest(base):
    stamp = (base / "LATEST").read_text().strip()
    require(re.fullmatch("[a-f0-9]{16}", stamp), "versão inválida")
    folder = base / stamp
    path = folder / "manifest.json"
    require(digest(path)[:16] == stamp, "manifesto alterado")
    return folder, json.loads(path.read_bytes())


def inputs(root):
    folder, m = latest(root / "full_review/synthesis")
    paths = {}

    def add(name, base, manifest):
        path = base / name
        require(digest(path) == manifest["files"][name], f"{name} alterado")
        paths[name] = path

    for name in ("matrix.csv", "trace.csv"):
        add(name, folder, m)
    if (root / "national/LATEST").exists():
        br, b = latest(root / "national")
        if (
            b["source"] == digest(folder / "manifest.json")
            and (br / "landscape/LATEST").exists()
        ):
            env, e = latest(br / "landscape")
            require(e["source"] == b["files"]["br.json"], "território incompatível")
            for name in ("points.csv", "documents.csv"):
                add(name, br, b)
            for name in ("annual.csv", "car_points.csv"):
                add(name, env, e)
    return paths, m["states"]


def validation(paths, expected):
    rows = read(paths["matrix.csv"])
    ids = {(r["unit"], r["criterion"]) for r in rows}
    require(
        rows
        and len(ids) == len(rows) == len({x[0] for x in ids}) * len(codes)
        and all(u and c in codes for u, c in ids),
        "grade de critérios inválida",
    )
    states = Counter(r["status"] for r in rows)
    require(
        states == Counter(expected) and set(states) <= {"C", "NC", "SE", "NA"},
        "estados divergentes",
    )
    reasons = Counter(r["reason"] or "sem_motivo" for r in rows if r["status"] == "SE")
    return dict(
        units=len(rows) // len(codes),
        states=states,
        reasons=reasons,
        positions=len(rows),
    )


def research(paths):
    trace = read(paths["trace.csv"])
    require(len({t["source_id"] for t in trace}) == len(trace), "fonte duplicada")
    refs = defaultdict(lambda: defaultdict(set))
    groups = defaultdict(list)
    for t in trace:
        if t["scope"] in ("", "unknown"):
            groups[t["pdf"], t["page"]].append(t)
        else:
            refs[t["indicators"]][t["scope"]].add(t["pdf"])
    out = []
    for (pdf, page), items in sorted(groups.items()):
        evidence = {}
        for t in items:
            ind = t["indicators"]
            evidence[ind] = {
                k: len(v - {pdf}) for k, v in refs[ind].items() if v - {pdf}
            }
        out.append(
            dict(
                pdf=pdf,
                page=page,
                events=sorted(set(t["event_id"] for t in items)),
                sources=[t["source_id"] for t in items],
                other_pdfs=evidence,
            )
        )
    return dict(
        pages=out, records=len(trace), routes=Counter(t["route"] for t in trace)
    )


def explore(paths):
    if "points.csv" not in paths:
        return dict(available=False)
    p = read(paths["points.csv"])
    ids = {r["point"] for r in p}
    strict = {
        r["point"] for r in p if r["explicit"] == "True" and r["uf_conflict"] == "False"
    }
    by = defaultdict(set)
    for h in read(paths["car_points.csv"]):
        require(
            h["point"] in ids and h["car"] not in by[h["point"]], "vínculo CAR inválido"
        )
        by[h["point"]].add(h["car"])
    docs = read(paths["documents.csv"])
    require(
        len(ids) == len(p) and len({d["document"] for d in docs}) == len(docs),
        "identificador repetido",
    )
    return dict(
        available=True,
        points=len(p),
        documents=len(docs),
        located=sum(int(r["points"]) > 0 for r in docs),
        no_car=sum(not by[i] for i in ids),
        multiple=sum(len(by[i]) > 1 for i in ids),
        strict=len(strict),
        sets={
            k: sorted({c for i in group for c in by[i]})
            for k, group in [
                ("todos", ids),
                ("explicitos", strict),
                ("unicos", {i for i in strict if len(by[i]) == 1}),
            ]
        },
    )


def inference(v):
    s = v["states"]
    den = v["positions"] - s.get("NA", 0)
    result = dict(
        applicable=den,
        score=round(100 * (s.get("C", 0) - s.get("NC", 0) - s.get("SE", 0)) / den, 4)
        if den
        else None,
        causal=False,
        environment=[],
    )
    return result


def sensitivity(paths, x, result):
    if not x["available"]:
        return result
    data = {}
    for r in read(paths["annual.csv"]):
        if r["layer"] != "CAR":
            continue
        pair = r["id"], int(r["year"])
        a, b = float(r["loss_ha"]), float(r["interior_ha"])
        require(
            pair not in data and 0 <= b <= a <= float(r["ha"]) + 0.01,
            "área ou ano inválido",
        )
        data[pair] = a, b
    require(
        set(data) == {(i, y) for i in x["sets"]["todos"] for y in range(2017, 2026)},
        "CAR sem série completa",
    )
    for level in ("todos", "explicitos", "unicos"):
        ids = set(x["sets"][level])
        hit = len({i for (i, _), (a, b) in data.items() if i in ids and a > 0})
        inside = len({i for (i, _), (a, b) in data.items() if i in ids and b > 0})
        result["environment"].append(
            dict(
                filter=level,
                n=len(ids),
                prodes=hit,
                inner=inside,
                percent=round(100 * hit / len(ids), 2) if ids else None,
            )
        )
    return result


def review(v, r, x, i):
    require(sum(v["reasons"].values()) == v["states"].get("SE", 0), "SE sem rastreio")
    require(i["causal"] is False, "inferência não autorizada")
    if x["available"]:
        require(
            set(x["sets"]["unicos"])
            <= set(x["sets"]["explicitos"])
            <= set(x["sets"]["todos"]),
            "recortes inconsistentes",
        )
        require(
            len(i["environment"]) == 3
            and all(
                0 <= a["inner"] <= a["prodes"] <= a["n"] == len(x["sets"][a["filter"]])
                for a in i["environment"]
            ),
            "denominador inválido",
        )
    queue = []
    for g in r["pages"]:
        queue.append(
            dict(
                task=key(g)[:16],
                pdf=g["pdf"],
                page=g["page"],
                events=len(g["events"]),
                action="Conferir cabeçalho e escopo antes de atribuir NC",
                conflicting=sum(len(a) > 1 for a in g["other_pdfs"].values()),
            )
        )
    return dict(queue=queue, unknown_preserved=True, scientific_validation=False)


def engineering(v, r, x, q):
    actions = []
    for reason, count in sorted(v["reasons"].items()):
        action = {
            "verificacao_tecnica": "Rever extração e integridade da página",
            "tensao_a_conferir": "Confrontar fontes antes de qualquer alteração",
            "vinculo_temporal": "Conferir datas e vigência",
            "ressalva_a_conferir": "Preservar ressalva na revisão",
        }.get(reason, "Preservar SE e aguardar evidência adicional")
        actions.append(dict(group=reason, count=count, action=action))
    if not x["available"]:
        actions.append(
            dict(
                group="territorio",
                count=1,
                action="Gerar --national e --landscape para a síntese atual",
            )
        )
    else:
        for k in ("multiple", "no_car"):
            if x[k]:
                actions.append(
                    dict(
                        group=k,
                        count=x[k],
                        action="Reter atribuição territorial até obter vínculo independente",
                    )
                )
    if q["queue"]:
        actions.append(
            dict(
                group="scope",
                count=len(q["queue"]),
                action="Conferir uma vez por página se a análise exigir escopo",
            )
        )
    return dict(
        actions=actions,
        identity_pending=sum(
            r["routes"].get(k, 0) for k in ("revisar", "revisar_pagina")
        ),
    )


class Bus:
    def __init__(self, db, version):
        self.db = db
        self.version = version
        self.log = []
        db.execute(
            "CREATE TABLE IF NOT EXISTS cache (id TEXT PRIMARY KEY, value TEXT, checksum TEXT)"
        )

    def ask(self, sender, role, job, context, fn):
        start = monotonic()
        uid = key([self.version, role, job, context])
        row = self.db.execute(
            "SELECT value,checksum FROM cache WHERE id=?", (uid,)
        ).fetchone()
        if row:
            value = json.loads(row[0])
            require(key(value) == row[1], "cache alterado")
        else:
            value = fn()
            payload = encode(value)
            with self.db:
                self.db.execute(
                    "INSERT OR IGNORE INTO cache VALUES(?,?,?)",
                    (uid, payload, key(value)),
                )
            value = json.loads(payload)
        self.log.append(
            dict(
                sender=sender,
                recipient=role,
                job=job,
                id=uid,
                result=key(value),
                cached=bool(row),
                ms=round((monotonic() - start) * 1000),
            )
        )
        return value


def investigate(paths, reason):
    groups = defaultdict(list)
    for r in read(paths["matrix.csv"]):
        if r["status"] == "SE" and r["reason"] == reason:
            groups[r["sources"] or r["unit"]].append(r["unit"] + "/" + r["criterion"])
    return [
        dict(reason=reason, source=k, positions=len(v), refs="|".join(sorted(v)))
        for k, v in sorted(groups.items())
    ]


def version_id():
    return key([digest(Path(__file__)), digest(Path(local_team.__file__)), codes])


def current(root):
    pointer = root / "agents/LATEST"
    if not pointer.is_file():
        return None
    paths, states = inputs(root)
    hashes = {k: digest(p) for k, p in paths.items()}
    stamp = key([version_id(), hashes, states])[:16]
    if pointer.read_text().strip() != stamp:
        return None
    folder = pointer.parent / stamp
    path = folder / "report.json"
    require(
        digest(path) == (folder / "report.sha256").read_text().strip(),
        "relatório de agentes alterado",
    )
    report = json.loads(path.read_bytes())
    require(report["inputs"] == hashes, "entradas incompatíveis")
    return report


def run(root):
    paths, states = inputs(root)
    hashes = {k: digest(p) for k, p in paths.items()}
    version = version_id()
    stamp = key([version, hashes, states])[:16]
    dest = root / "agents"
    dest.mkdir(exist_ok=True)
    with closing(sqlite3.connect(dest / "local.sqlite", timeout=30)) as db:
        bus = Bus(db, version)
        send = bus.ask
        v = send(
            "coordenação",
            "validação",
            "grade",
            [hashes["matrix.csv"], states],
            lambda: validation(paths, states),
        )
        r = send(
            "validação",
            "pesquisa",
            "escopos",
            hashes["trace.csv"],
            lambda: research(paths),
        )
        matches = (
            send(
                "pesquisa",
                "exploração",
                "analogias locais",
                hashes["trace.csv"],
                lambda: local_team.neighbors(paths["trace.csv"]),
            )
            if r["pages"]
            else []
        )
        x = send(
            "coordenação",
            "exploração",
            "vínculos",
            {
                k: w
                for k, w in hashes.items()
                if k in ("points.csv", "documents.csv", "car_points.csv")
            },
            lambda: explore(paths),
        )
        i = send(
            "exploração",
            "inferência",
            "sensibilidade",
            [v, x, hashes.get("annual.csv")],
            lambda: sensitivity(paths, x, inference(v)),
        )
        q = send(
            "inferência",
            "validação",
            "revisão",
            [v, r, x, i],
            lambda: review(v, r, x, i),
        )
        cases = []
        for reason in ("verificacao_tecnica", "vinculo_temporal", "tensao_a_conferir"):
            if v["reasons"].get(reason):
                found = send(
                    "validação",
                    "pesquisa",
                    reason,
                    hashes["matrix.csv"],
                    lambda: investigate(paths, reason),
                )
                require(
                    sum(item["positions"] for item in found) == v["reasons"][reason],
                    "revisão incompleta",
                )
                cases.extend(found)
        e = send(
            "validação",
            "engenharia",
            "prioridades",
            [v, r, x, q],
            lambda: engineering(v, r, x, q),
        )
    report = dict(
        version=version,
        inputs=hashes,
        validation=v,
        research=r,
        analogies=matches,
        execution=dict(local_jobs=len(bus.log), remote_jobs=0),
        exploration={k: z for k, z in x.items() if k != "sets"},
        inference=i,
        review=q,
        engineering=e,
        batches=Counter(item["reason"] for item in cases),
        model_calls=0,
    )
    again, expected = inputs(root)
    require(
        expected == states and hashes == {k: digest(p) for k, p in again.items()},
        "entrada mudou durante execução",
    )
    with TemporaryDirectory(dir=dest) as temp:
        stage = Path(temp)
        (stage / "report.json").write_text(encode(report), encoding="utf8")
        (stage / "report.sha256").write_text(digest(stage / "report.json"))
        write(stage / "cases.csv", cases, ["reason", "source", "positions", "refs"])
        write(stage / "actions.csv", e["actions"], ["group", "count", "action"])
        write(
            stage / "scope.csv",
            q["queue"],
            ["task", "pdf", "page", "events", "action", "conflicting"],
        )
        write(
            stage / "messages.csv",
            [
                {k: z for k, z in m.items() if k not in ("cached", "ms")}
                for m in bus.log
            ],
            ["sender", "recipient", "job", "id", "result"],
        )
        out = dest / stamp
        if out.exists():
            require(
                all(
                    (out / p.name).is_file() and digest(out / p.name) == digest(p)
                    for p in stage.iterdir()
                ),
                "edição alterada",
            )
        else:
            stage.rename(out)
        token = uuid.uuid4().hex
        pointer = dest / (token + ".tmp")
        pointer.write_text(stamp)
        os.replace(pointer, dest / "LATEST")
    print(
        encode(
            dict(
                edition=stamp,
                reused=sum(m["cached"] for m in bus.log),
                jobs=len(bus.log),
                local_executed=sum(not m["cached"] for m in bus.log),
                remote_executed=0,
                model_calls=0,
                ms=sum(m["ms"] for m in bus.log),
            )
        )
    )
    return out


def consult(root, folder, budget):
    report = current(root)
    require(
        report
        and (folder / "report.json").read_text(encoding="utf8") == encode(report),
        "edição divergente",
    )
    paths, _ = inputs(root)
    require(
        digest(paths["trace.csv"]) == report["inputs"]["trace.csv"], "fontes alteradas"
    )
    result = local_team.second_opinion(
        root / "agents" / "opinions", paths["trace.csv"], report["analogies"], budget
    )
    path = folder / ("opinion-" + key(result)[:16] + ".json")
    path.write_text(encode(result), encoding="utf8")
    print(encode({k: v for k, v in result.items() if k != "results"}))
    print(path)
