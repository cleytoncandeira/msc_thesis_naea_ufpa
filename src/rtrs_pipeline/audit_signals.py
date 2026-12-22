"""Screen RTRS evidence for explicit language. No automatic compliance decisions."""

import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict


def fold(s):
    return (
        "".join(
            c
            for c in unicodedata.normalize("NFD", s.lower())
            if not unicodedata.combining(c)
        )
        .replace("‐", "-")
        .replace("–", "-")
    )


NC = re.compile(
    r"\b(?:nao[- ]{0,2}conformidades?|no[ -]conformidad(?:es)?|non[ -]?conformit(?:y|ies)|n/?cs?)\b"
)
NEG = re.compile(
    r"(?:nao (?:houve|ha|apresentou|recebeu|foram? (?:identificadas?|encontradas?|registradas?|constatadas?)|foi (?:identificada|encontrada|registrada|constatada))|nenhumas?|sem|no se (?:detectaron|identificaron|encontraron)|no hubo|sin|no evidence of|no)\s+(?:(?:qualquer|nenhuma|novas?|outras?|nuevas?|any|new) )?$"
)
POS = re.compile(
    r"\b(?:identificad[ao]s?|verificad[ao]s?|detectad[ao]s?|evidenciad[ao]s?|constatad[ao]s?|registrad[ao]s?|levantad[ao]s?|emitid[ao]s?|recebeu|receberam|apresentou|apresentaram|tiveram|teve|houve|gerou|gerando|gerad[ao]s?|levou a|levando a|resultou em|abert[ao]s?|lavrad[ao]s?) (?:assim )?(?:(?:uma|a|as|duas|algumas|\d+) )?$"
)
LEVEL = re.compile(r"\b(maior|menor|mayor|minor|major)\b")
IND = re.compile(r"(?<![\d.])([1-5]\.\d{1,2}\.\d{1,2})(?!\d)")
NA = re.compile(
    r"^(?:(?:este )?criterio )?(?:nao aplicavel|nao se aplica|no aplica|not applicable|n/a)(?:$|[.:; -])"
)


def classify(before, after):
    pre = before[-90:].lstrip()
    post = after[:110].strip()
    lead = re.sub(
        r"^(?:(?:maior|menor|mayor|major|minor)\b|[ :,-]|\d+\.\d+\.\d+)+", "", post
    )
    if NEG.search(pre) or re.match(r"(?:were |was )?not (?:found|identified)", post):
        return "negated"
    if re.match(r"(?:nao |ainda nao |no |not )", lead) and re.search(
        r"\b(?:encerr|fech|corrig|sanad|cerrad|closed)", lead[:40]
    ):
        return "check_negation"
    if re.match(
        r"(?:(?:foi|foram|esta|estao|was|were|fue|se encuentra) )?(?:encerrad|fechad|cerrad|closed)",
        lead,
    ):
        return "closure_reported"
    if re.match(
        r"(?:(?:foi|foram|esta|estao|was|were) )?(?:corrigid|sanad|corrected)", lead
    ):
        return "correction_reported"
    if re.match(
        r"(?:permanece|continua|ainda esta|esta) (?:em aberto|aberta|pendente)", lead
    ):
        return "explicitly_open"
    if re.search(
        r"\b(?:caso|se houver|pode gerar|podera gerar|evitar|risco de|correcao d[ae]s?|tratamento d[ae]s?|fechamento d[ae]s?) [^.;]{0,20}$",
        pre,
    ):
        return "context_only"
    if POS.search(pre) or re.match(
        r"(?:foi aberta|foram abertas|foi identificada|foram identificadas)\b", lead
    ):
        return "finding_language"
    if re.match(r"^(?::|(?:maior|menor|mayor|major|minor)\b|\d+\.\d+\.\d+)", post):
        return "label_only"
    return "unclear"


def detect(text):
    raw = " ".join(text.split())
    t = fold(raw)
    matches = list(NC.finditer(t))
    for i, m in enumerate(matches):
        left = matches[i - 1].end() if i else 0
        right = matches[i + 1].start() if i + 1 < len(matches) else len(t)
        pre = t[left : m.start()]
        post = t[m.end() : right]
        scope = re.split(r"(?<!\d)\.\s+|[!?]", post[:110])[0]
        level = (
            sorted(set(LEVEL.findall(scope)))
            if re.match(
                r"^\s*(?:[:(]|\d|indicador|maior|menor|mayor|major|minor)", scope
            )
            else []
        )
        yield dict(
            signal=classify(pre, post),
            term=m[0],
            severity_terms=" ".join(level),
            nearby_indicators=" ".join(sorted(set(IND.findall(scope)))),
            excerpt=raw[max(0, m.start() - 90) : min(right, m.end() + 150)],
        )


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write(path, data, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(data)


def main(root):
    src = root / "audit_cells"
    out = root / "audit_signals"
    out.mkdir(exist_ok=True)
    data = read(src / "evidence.csv")
    blocks = {r["block_id"]: r for r in read(src / "blocks.csv")}
    positions = []
    events = []
    seen = set()
    samples = defaultdict(list)
    for r in data:
        k = r["block_id"]
        c = r["criterion_id"]
        if (k, c) in seen or k not in blocks:
            raise ValueError((k, c))
        seen.add((k, c))
        base = {
            x: r[x]
            for x in ["block_id", "pdf", "criterion_id", "marker_page", "marker_line"]
        }
        raw = r["candidate"]
        hits = list(detect(raw))
        extra = list(detect(r["possible_continuation"]))
        for field, items in [("candidate", hits), ("possible_continuation", extra)]:
            for j, event in enumerate(items, 1):
                events.append(dict(**base, source=field, sequence=j, **event))
        tags = sorted({e["signal"] for e in hits})
        if not raw:
            group = "missing"
        elif len(tags) > 1:
            group = "mixed"
        elif tags:
            group = tags[0]
        elif NA.match(fold(raw.strip())):
            group = "not_applicable_wording"
        else:
            group = "no_explicit_nc_term"
        row = dict(
            **base,
            group=group,
            signals=" ".join(tags),
            mentions=len(hits),
            unlinked_mentions=len(extra),
            flags=r["flags"],
            decision="unvalidated",
        )
        positions.append(row)
        samples[group].append(
            dict(
                **row,
                text=raw,
                continuation=r["possible_continuation"],
                human_label="",
                notes="",
            )
        )
    if len(data) != len(blocks) * 28:
        raise ValueError("Check block inventory")
    review = []
    for group, items in sorted(samples.items()):
        used = set()
        for x in sorted(
            items,
            key=lambda x: hashlib.sha256(
                (x["block_id"] + "|" + x["criterion_id"]).encode()
            ).digest(),
        ):
            if x["pdf"] in used:
                continue
            used.add(x["pdf"])
            review.append(x)
            if len(used) == 10:
                break
    write(out / "positions.csv", positions, list(positions[0]))
    write(
        out / "mentions.csv",
        events,
        "block_id pdf criterion_id marker_page marker_line source sequence signal term severity_terms nearby_indicators excerpt".split(),
    )
    write(out / "sample_template.csv", review, list(review[0]))
    result = dict(
        positions=len(data),
        groups=Counter(x["group"] for x in positions),
        positions_with_term=sum(bool(x["mentions"]) for x in positions),
        positions_with_unlinked_term=sum(
            bool(x["unlinked_mentions"]) for x in positions
        ),
        main_mentions=Counter(
            x["signal"] for x in events if x["source"] == "candidate"
        ),
        sample=len(review),
    )
    s = json.dumps(result, indent=2)
    (out / "summary.json").write_text(s, encoding="utf8")
    print(s)
