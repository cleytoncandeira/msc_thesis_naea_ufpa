"""Local screening at indicator level, deliberately separate from adjudication."""

import hashlib
import http.client
import json
import os
import re

from .conditions import QUESTIONS, SYSTEM, propose, schema
from .domain import norm
from .pilot_review import clean, export_history, screen
from .score_audit import IDS, URL
from .storage import read, write

# Screening questions paraphrased from the Brazilian Soy 4.0 interpretation.
RULES = {
    "4.5.1": (
        33,
        "O mapa delimita vegetação nativa, produção e hidrografia da unidade? A guarda central pelo gestor do grupo é opcional. Não exija mapa central. Áreas abertas não equivalem automaticamente a áreas produtivas.",
        "5.2",
    ),
    "4.5.2": (
        33,
        "Há execução e acompanhamento de plano de conservação tanto da flora nativa quanto da fauna silvestre?",
        "4.1",
    ),
    "4.5.3": (
        34,
        "Há proteção para espécies raras e em risco, inclusive as de presença temporária, com restrição de caça e coleta?",
        "4.1",
    ),
    "5.2.1": (
        37,
        "O levantamento cartográfico cobre toda a rede hídrica e informa o estado da mata nas margens?",
        "4.5",
    ),
    "5.2.2": (
        37,
        "Primeiro avalie a retirada da vegetação ciliar. Se o auditor registra ausência de remoção, sugira NA para revisão. Se incerta, U. Somente onde houve retirada, a recuperação tem calendário e plano já em execução?",
        "4.5",
    ),
}
FIELDS = ["status", "principal", "cruzada", "justificativa"]


def numbered(text, prefix):
    pieces = re.split(r"(?<=[.!?])\s+(?=[A-ZÁÀÂÃÉÊÍÓÔÕÚÇ0-9])", text.strip())
    return {prefix + str(i): v for i, v in enumerate(pieces, 1) if v.strip()}


def request_packet(p):
    data = dict(
        p, direct=numbered(p["direct"], "P"), support=numbered(p["support"], "X")
    )
    data.pop("question")
    data["perguntas"] = QUESTIONS[p["indicator"]]
    return data, schema(data)


def evaluate(p, data, selected):
    questions = data["perguntas"]
    if not isinstance(selected, dict) or set(selected) != set(questions):
        raise ValueError("Condições incompletas")
    rows = []
    votes = {}
    sources = {"principal": set(), "cruzada": set()}
    for key, question in questions.items():
        item = selected[key]
        if (
            not isinstance(item, dict)
            or set(item) != {"resposta", "principal", "cruzada"}
            or item["resposta"] not in ("sim", "nao", "incerto")
        ):
            raise ValueError("Resposta inválida em " + key)
        vote = item["resposta"]
        quote = decode(
            p,
            data,
            {
                "status": "U",
                "principal": item["principal"],
                "cruzada": item["cruzada"],
                "justificativa": question,
            },
        )
        votes[key], reason = screen(p["indicator"], key, vote, quote, ABSENT, PRESENT)
        for name, ids in sources.items():
            ids.update(item[name])
        rows.append(
            {
                "block_id": p["block_id"],
                "pdf": p["pdf"],
                "indicator": p["indicator"],
                "page": p["page"],
                "other_page": p["other_page"],
                "condition": key,
                "question": question,
                "model_answer": vote,
                "answer": votes[key],
                "reason": reason,
                "selected_ids": json.dumps(item),
                "principal": quote["principal"],
                "cruzada": quote["cruzada"],
            }
        )
    for row in rows:
        row["recovered_id"] = ""
        row["recovered_text"] = ""
        if (
            p["indicator"] == "4.5.1"
            and row["reason"] == "revisar_vinculo"
            and row["condition"] == "vegetacao"
        ):
            for sid, sentence in data["direct"].items():
                if (
                    sid in sources["principal"]
                    and re.search(
                        r"mapas? (?:indicando|que indicam|mostrando|mostram) .{0,120}vegetacao nativa",
                        clean(sentence),
                    )
                    and not re.search(r"\b(?:nao|sem|exceto|nc)\b", clean(sentence))
                ):
                    row.update(
                        answer="sim",
                        reason="mapa_mesma_avaliacao",
                        recovered_id=sid,
                        recovered_text=sentence,
                    )
                    votes["vegetacao"] = "sim"
                    break
    raw, why, nc = propose(data, votes)
    if nc:
        sources["principal"] = {nc}

    def join(name, field):
        return "\n".join(v for k, v in data[field].items() if k in sources[name])

    response = {
        "status": raw,
        "justificativa": why,
        "principal": join("principal", "direct"),
        "cruzada": join("cruzada", "support"),
    }
    result = guard(p, response)
    if result["status"] == "NA" and raw != "NA":
        result.update(status="U", control="revisar_retirada")
    if (
        raw == "NA"
        and result["control"] != "sem_remocao_identificada_revisar_historico"
    ):
        result.update(status="U", control="revisar_retirada")
    result.update(
        model_status="",
        rule_status=raw,
        confirmed=sum(v == "sim" and k != "retirada" for k, v in votes.items()),
        components=len(votes) - int("retirada" in votes),
    )
    if "retirada" in votes:
        result["trigger"] = votes["retirada"]
    if result["status"] == "NA" and re.search(
        r"regener|recuper|restaur|passivo", clean(p["direct"])
    ):
        result.update(status="U", control="revisar_passivo")
    return result, rows


def decode(p, data, answer):
    if not isinstance(answer, dict) or set(answer) != set(FIELDS):
        raise ValueError("Formato inválido")
    result = dict(answer)
    for field, source in [("principal", "direct"), ("cruzada", "support")]:
        ids = answer[field]
        if (
            not isinstance(ids, list)
            or len(ids) > 8
            or any(not isinstance(i, str) or i not in data[source] for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("Identificador inválido")
        result[field] = "\n".join(t for k, t in data[source].items() if k in ids)
    if (
        result["status"] not in ("U", "C", "NC", "NA")
        or not isinstance(result["justificativa"], str)
        or not result["justificativa"].strip()
    ):
        raise ValueError("Resposta incompleta")
    if result["status"] != "U" and not result["principal"]:
        raise ValueError("Falta evidência direta")
    return result


def failure(message):
    return {
        "status": "U",
        "model_status": "",
        "rule_status": "",
        "control": "erro_tecnico",
        "principal": "",
        "cruzada": "",
        "justificativa": str(message),
    }


def packets(rows):
    idx = {}
    for x in rows:
        if (
            x["version_hint"] != "4.0"
            or x["possible_blank"].lower() != "false"
            or x["origin"] != "original"
            or not x["passage"].strip()
        ):
            continue
        k = x["block_id"], x["criterion_id"]
        if k in idx:
            raise ValueError("Posição duplicada")
        idx[k] = x
    for b in sorted({k[0] for k in idx}):
        for i, (page, question, related) in RULES.items():
            c = i.rsplit(".", 1)[0]
            direct = idx.get((b, c))
            if not direct:
                continue
            other = idx.get((b, related))
            if other and other["pdf"] != direct["pdf"]:
                raise ValueError("PDF divergente")
            yield {
                "block_id": b,
                "pdf": direct["pdf"],
                "indicator": i,
                "reference_page": page,
                "question": question,
                "criterion": c,
                "page": direct["marker_page"],
                "direct": direct["passage"],
                "related": related,
                "other_page": other["marker_page"] if other else "",
                "support": other["passage"] if other else "",
            }


def check(p, response):
    if (
        set(response) != set(FIELDS)
        or not all(isinstance(v, str) for v in response.values())
        or response["status"] not in ("C", "NC", "NA", "U")
        or not response["justificativa"].strip()
    ):
        raise ValueError("Formato inválido")
    for k, source in [("principal", "direct"), ("cruzada", "support")]:
        if response[k] and (not response[k].strip() or response[k] not in p[source]):
            raise ValueError("Citação não localizada")
    if response["status"] != "U" and len(response["principal"].strip()) < 12:
        raise ValueError("Falta evidência direta")
    return response


# Minimum textual anchors for proposals, never proof of legal compliance.
REQUIRED = {
    "4.5.1": [
        r"mapa|cartograf",
        r"vegetacao nativa|mata nativa",
        r"producao|cultivo|lavoura|agricola|produtiv",
        r"cursos? d(e |.?)agua|hidrograf|rios\b",
    ],
    "4.5.2": [
        r"plano",
        r"execu|implement|em andamento",
        r"monitor|acompanh",
        r"flora|vegetacao nativa",
        r"fauna|vida silvestre",
    ],
    "4.5.3": [
        r"especies? (?:rar|ameacad|em perigo)|risco de extincao",
        r"temporari|migratori",
        r"cac[ar]",
        r"coleta",
        r"proibid|vedad|nao (?:e |sao )?permitid",
    ],
    "5.2.1": [
        r"mapa|mapea|cartograf",
        r"todos os (?:cursos|rios)|toda a (?:rede|hidrografia)|totalidade dos cursos",
        r"matas?|vegetacao (?:ciliar|riparia)",
    ],
    "5.2.2": [
        r"plano",
        r"cronograma|calendario|prazos",
        r"execu|implement|andamento",
        r"restaura|recuper|recompos",
    ],
}
ABSENT = re.compile(
    r"\bnao ha areas ciliares de onde a vegetacao natural tenha sido removida\b|\b(?:nao (?:foram? |foi )?(?:evidenciad\w*|identificad\w*|constatad\w*|observad\w*|houve|ha)|ausencia de|sem)\b[^.;]{0,65}\b(?:remocao|retirada|supressao|desmatamento)"
)
PRESENT = re.compile(
    r"\b(?:houve|ocorreu|identificad\w*|constatad\w*)\b[^.;]{0,55}\b(?:remocao|retirada|supressao|desmatamento)|vegetacao (?:natural |ciliar )*(?:foi |foi parcialmente )?(?:removida|suprimida)"
)


def guard(p, response):
    code = p["indicator"]
    raw = response["status"]
    quote = clean(response["principal"])
    full = norm(p["direct"])

    def result(status, why):
        return dict(response, status=status, model_status=raw, control=why)

    if code == "5.2.2":
        absent = bool(ABSENT.search(full))
        present = bool(PRESENT.search(ABSENT.sub("", full)))
        if absent and (
            present
            or re.search(
                r"\b(?:exceto|porem|mas|contudo|ressalva|outra fazenda|historico)\b",
                full,
            )
        ):
            return result("U", "contexto_conflitante")
        if (
            absent
            and ABSENT.search(quote)
            and re.search(r"ciliar|ripari|margens", quote)
            and not re.search(
                r"\b(?:plano|restaura|recuperacao|passivo|pendente)\b", full
            )
        ):
            return result("NA", "sem_remocao_identificada_revisar_historico")
        if not present and raw in ("NC", "C"):
            return result("U", "remocao_nao_demonstrada")
    if raw == "NA" and not re.search(
        r"\b(?:nao aplicavel|nao se aplica|fora do escopo|no aplica)\b", quote
    ):
        return result("U", "sem_dispensa_explicita")
    if raw == "NC" and re.search(
        r"nao (?:configura|constitui) (?:uma )?infracao|nao ha mencao|ausencia de mencao|nao foi mencionad",
        norm(response.get("justificativa", "")),
    ):
        return result("U", "justificativa_nao_sustenta_nc")
    if raw == "NC":
        explicit = re.search(
            r"\b(?:nao[ -]conformidade|nc|descumprimento|nao (?:cumpre|atende))\b",
            quote,
        )
        if (
            not explicit
            or not re.search(r"(?<![\d.])" + re.escape(code) + r"(?!\d|\.\d)", quote)
            or re.search(
                r"nao (?:houve|ha|foi|foram)|sem nc|nenhuma|encerrad|corrigid|anterior|regularizad",
                full,
            )
        ):
            return result("U", "sem_constatacao_explicita_vinculada")
    if raw == "C":
        if any(not re.search(pattern, quote) for pattern in REQUIRED[code]):
            return result("U", "componentes_nao_demonstrados")
        if re.search(
            r"\b(?:exceto|parcial\w*|ausencia|incomplet\w*|pendente|nao conformidade|nc|nao (?:ha|possui|apresentou|contem|foi|foram|inclui|abrange))\b",
            full,
        ):
            return result("U", "ressalva_no_relato")
    return result(raw, "manter_proposta")


CONDITION_FIELDS = [
    "block_id",
    "pdf",
    "indicator",
    "page",
    "other_page",
    "condition",
    "question",
    "model_answer",
    "answer",
    "reason",
    "recovered_id",
    "recovered_text",
    "selected_ids",
    "principal",
    "cruzada",
    "key",
]


def audit_existing(folder, tasks):
    path = folder / "model_suggestions.csv"
    if not path.exists():
        return
    index = {(p["block_id"], p["indicator"]): p for p in tasks}
    out = []
    details = []
    for row in read(path):
        p = index.get((row["block_id"], row["indicator"]))
        if not p or p["pdf"] != row["pdf"]:
            raise ValueError("Entrada incompatível com o piloto")
        r = {k: row[k] for k in FIELDS}
        r["status"] = row.get("model_status", row["status"])
        if row.get("control") == "erro_tecnico" or r["justificativa"].startswith(
            "Revisar saída:"
        ):
            evaluated = failure(r["justificativa"])
        elif "rule_status" in row:
            data, _ = request_packet(p)
            evaluated, conditions = evaluate(p, data, json.loads(row["selected_ids"]))
            details.extend(dict(x, key=row["key"]) for x in conditions)
        elif "selected_ids" in row:
            data, _ = request_packet(p)
            evaluated = guard(p, decode(p, data, json.loads(row["selected_ids"])))
        else:
            evaluated = guard(p, check(p, r))
        out.append({**row, **evaluated, "previous_status": row["status"]})
    write(folder / "pilot_conditions.csv", details, CONDITION_FIELDS)
    if out:
        write(
            folder / "pilot_audit.csv",
            out,
            list(dict.fromkeys(k for row in out for k in row)),
        )


def api(route, payload=None, timeout=300):
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=timeout)
    try:
        conn.request(
            "POST" if payload else "GET",
            "/api/" + route,
            json.dumps(payload) if payload else None,
            {"Content-Type": "application/json"},
        )
        r = conn.getresponse()
        if r.status != 200:
            raise RuntimeError(f"Ollama HTTP {r.status}")
        return json.loads(r.read())
    finally:
        conn.close()


def chat(req):
    for attempt in (1, 2):
        try:
            return api("chat", req)
        except (OSError, http.client.HTTPException) as exc:
            if attempt == 2:
                raise ValueError(
                    f"Ollama após 2 tentativas ({type(exc).__name__}) {exc}"
                ) from exc
            print(f"Ollama {type(exc).__name__}, repetindo uma vez", flush=True)


def run(folder, limit):
    tasks = list(packets(read(folder / "results.csv")))
    if not tasks:
        raise ValueError("Sem blocos elegíveis")
    source = folder / "model_inputs.csv"
    if limit == 0 and source.exists() and (folder / "model_suggestions.csv").exists():
        original = read(source)
        if original != [{k: str(v) for k, v in task.items()} for task in tasks]:
            raise ValueError(
                "Entradas divergentes. Preserve a edição e confira as fontes antes da auditoria."
            )
    write(source, tasks, list(tasks[0]))
    write(
        folder / "crosswalk.csv",
        [
            {
                "indicator": i,
                "reference": URL,
                "page": RULES[i][0] if i in RULES else "",
                "question": RULES[i][1] if i in RULES else "",
                "related": RULES[i][2] if i in RULES else "",
                "mapped": i in RULES,
            }
            for i in IDS
        ],
        ["indicator", "reference", "page", "question", "related", "mapped"],
    )
    write(
        folder / "condition_catalog.csv",
        [
            {"indicator": i, "condition": k, "question": q}
            for i, qs in QUESTIONS.items()
            for k, q in qs.items()
        ],
        ["indicator", "condition", "question"],
    )
    export_history(folder, tasks)
    if limit == 0:
        audit_existing(folder, tasks)
        return
    name = "qwen3:8b"
    model = next(
        (x["digest"] for x in api("tags")["models"] if x["name"] == name), None
    )
    if not model:
        raise RuntimeError("Execute ollama pull qwen3:8b")
    cache = folder / "model_cache"
    cache.mkdir(exist_ok=True)
    out = []
    details = []
    calls = 0
    for p in tasks:
        data_in, schema = request_packet(p)
        selected = {}
        req = {
            "model": name,
            "stream": False,
            "think": False,
            "format": schema,
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 600},
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps(data_in, ensure_ascii=False)},
            ],
        }
        fingerprint = hashlib.sha256(
            json.dumps([model, req], sort_keys=True).encode()
        ).hexdigest()
        f = cache / (fingerprint + ".json")
        if not f.exists() and calls >= limit:
            continue
        try:
            if f.exists():
                selected = json.loads(f.read_text(encoding="utf8"))
                evaluated, rows = evaluate(p, data_in, selected)
            else:
                if len(p["direct"]) + len(p["support"]) > 9500:
                    raise ValueError("Contexto longo")
                calls += 1
                print(f"Ollama {calls}/{limit} {p['pdf']} {p['indicator']}", flush=True)
                data = chat(req)
                if data.get("done_reason") == "length":
                    raise ValueError("Resposta truncada")
                selected = json.loads(data["message"]["content"])
                evaluated, rows = evaluate(p, data_in, selected)
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(selected), encoding="utf8")
                os.replace(tmp, f)
            details.extend(dict(row, key=fingerprint) for row in rows)
        except (ValueError, KeyError, TypeError) as exc:
            print(f"Erro técnico {p['pdf']} {p['indicator']} — {exc}", flush=True)
            evaluated = failure(exc)
        out.append(
            dict(
                block_id=p["block_id"],
                pdf=p["pdf"],
                indicator=p["indicator"],
                model=model,
                key=fingerprint,
                page=p["page"],
                other_page=p["other_page"],
                selected_ids=json.dumps(selected, ensure_ascii=False),
                **evaluated,
            )
        )
    if out:
        dest = folder / "model_suggestions.csv"
        tmp = dest.with_suffix(".tmp")
        write(tmp, out, list(dict.fromkeys(k for row in out for k in row)))
        if dest.exists():
            old = dest.read_bytes()
            if old != tmp.read_bytes():
                backup = cache / (
                    "previous_" + hashlib.sha256(old).hexdigest() + ".csv"
                )
                if not backup.exists():
                    backup.write_bytes(old)
        write(
            folder / "model_conditions.csv",
            details,
            CONDITION_FIELDS,
        )
        os.replace(tmp, dest)
        errors = sum(row["control"] == "erro_tecnico" for row in out)
        print(
            f"Registros {len(out)}/{len(tasks)} | erros técnicos {errors} | condições {len(details)}"
        )
