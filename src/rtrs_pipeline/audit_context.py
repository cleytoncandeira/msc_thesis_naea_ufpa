"""Contextual screening. Exact text groups are sensitivity checks, never event IDs."""

import hashlib
import json
import re
from collections import Counter, defaultdict

from .audit_signals import NC, detect
from .domain import fold
from .storage import read, write

code = re.compile(r"(?<![\d.])([1-5]\.\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)(?!\d|\.\d)")
end = re.compile(r"[!?]|\.(?=\s|$)")
farm = re.compile(
    r"\b(?:[Ff]azenda|[Ff]inca) [A-ZÀ-Ý][\w-]*(?: (?:d[aeo]s? )?[A-ZÀ-Ý][\w-]*){0,5}\b"
)
lead = re.compile(
    r"^(?:[\s:()/-]+|(?:foi aberta|foram abertas|foi identificada|indicador(?:es)?|itens|item|no|nos|na|nas|ao|aos|para|o|os|em|com|referente|relacionada[s]?|menor|maior|mayor|de|do|da|n°|nº)\b)*$"
)
sep = re.compile(r"^(?:[\s,;/()&-]+|(?:e|y|menor|maior|mayor|indicador(?:es)?)\b)*$")


def links(post):
    found = []
    last = 0
    for m in code.finditer(post):
        if not (sep if found else lead).fullmatch(post[last : m.start()]):
            break
        level = re.match(r"\s*\((maior|menor|mayor|minor|major)\)", post[m.end() :])
        found.append((m[1], level[1] if level else ""))
        last = m.end()
    return found


def parse(raw):
    raw = " ".join(raw.split())
    text = fold(raw)
    hits = list(NC.finditer(text))
    for i, (m, det) in enumerate(zip(hits, detect(raw))):
        a = hits[i - 1].end() if i else 0
        b = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        a = max([a] + [x.end() for x in end.finditer(text, a, m.start())])
        stop = end.search(text, m.end(), b)
        if stop:
            b = stop.start()
        segment = raw[a:b].strip()
        scope = fold(segment)
        hint = "unknown"
        if re.search(r"\b(?:somente|apenas) uma das fazendas", scope):
            hint = "restricted_quantifier"
        elif re.search(r"\b(?:todas as|todas essas) fazendas", scope):
            hint = "all_wording"
        elif re.search(
            r"\b(?:uma|duas|tres|quatro|cinco|algumas|parte) das fazendas", scope
        ):
            hint = "subset_wording"
        elif re.search(r"\b(?:fazendas|propriedades|fincas)\b", scope):
            hint = "plural_wording"
        elif re.search(r"\b(?:fazenda|propriedade|finca)\b", scope):
            hint = "singular_wording"
        past = bool(
            re.search(
                r"\b(?:anterior|passada|passado|previous|ultima auditoria)\b", scope
            )
        )
        yield (
            dict(
                sequence=i + 1,
                signal=det["signal"],
                scope_hint=hint,
                prior_wording=past,
                farm_hints=" | ".join(dict.fromkeys(farm.findall(segment))),
                segment=segment,
            ),
            links(text[m.end() : b]),
        )


def digest(t):
    return hashlib.sha256(t.encode("utf8")).hexdigest()


def main(root):
    src = root / "audit_cells"
    data = read(src / "evidence.csv")
    blocks = {x["block_id"]: x for x in read(src / "blocks.csv")}
    out = root / "audit_context"
    out.mkdir(exist_ok=True)
    mentions = []
    references = []
    groups = defaultdict(list)
    seen = set()
    for row in data:
        k = row["block_id"]
        c = row["criterion_id"]
        if (k, c) in seen:
            raise ValueError("Duplicate position")
        seen.add((k, c))
        base = {
            x: row[x]
            for x in [
                "block_id",
                "pdf",
                "criterion_id",
                "marker_page",
                "marker_line",
                "flags",
            ]
        }
        for field in ["candidate", "possible_continuation"]:
            raw = row[field]
            if not raw:
                continue
            h = digest(c + "|" + " ".join(raw.split()))
            events = list(parse(raw))
            if field == "candidate" and events:
                groups[h].append((row, events))
            for event, refs in events:
                record = dict(
                    **base,
                    group_standard_hint=bool(
                        re.search(
                            r"certificacao grupal|group certification|certificacion grupal",
                            fold(event["segment"]),
                        )
                    ),
                    source=field,
                    text_id=h,
                    **event,
                )
                parents = {".".join(v.split(".")[:2]) for v, _ in refs}
                state = (
                    "none"
                    if not parents
                    else "same"
                    if parents == {c}
                    else "mixed"
                    if c in parents
                    else "other"
                )
                mentions.append(dict(**record, reference_check=state))
                for v, level in refs:
                    references.append(
                        dict(
                            **record,
                            indicator=v,
                            explicit_level=level,
                            same_criterion=v.startswith(c + "."),
                        )
                    )
    if seen != {
        (k, f"{p}.{j}")
        for k in blocks
        for p, n in enumerate([3, 5, 4, 5, 11], 1)
        for j in range(1, n + 1)
    }:
        raise ValueError("Incomplete positions")
    main_events = [x for x in mentions if x["source"] == "candidate"]
    by = defaultdict(Counter)
    repeats = []
    queue = []
    for h, items in groups.items():
        c = items[0][0]["criterion_id"]
        by[c]["positions_with_term"] += len(items)
        by[c]["distinct_texts"] += 1
        if any(e["signal"] == "finding_language" for e, _ in items[0][1]):
            by[c]["finding_positions"] += len(items)
            by[c]["finding_texts"] += 1
        first, events = items[0]
        signals = sorted({e["signal"] for e, _ in events})
        cross = any(not v.startswith(c + ".") for _, refs in events for v, _ in refs)
        caution = (
            cross
            or len(signals) > 1
            or any(
                e["signal"] in ("negated", "closure_reported", "correction_reported")
                for e, _ in events
            )
        )
        queue.append(
            dict(
                priority=1 if caution else 2,
                text_id=h,
                copies=len(items),
                pdf_count=len({x["pdf"] for x, _ in items}),
                criterion_id=c,
                example_block=first["block_id"],
                example_pdf=first["pdf"],
                marker_page=first["marker_page"],
                signals=" ".join(signals),
                cross_reference=cross,
                text=first["candidate"],
                language_review="",
                notes="",
            )
        )
        if len(items) > 1:
            for x, _ in items:
                b = blocks[x["block_id"]]
                repeats.append(
                    dict(
                        text_id=h,
                        copies=len(items),
                        block_id=x["block_id"],
                        criterion_id=c,
                        pdf=x["pdf"],
                        date_raw=b["date_raw"],
                        organization=b["organization_candidate"],
                    )
                )
    queue.sort(key=lambda r: (r["priority"], -r["copies"], r["text_id"]))
    stats = []
    for c in sorted({c for k, c in seen}, key=lambda v: tuple(map(int, v.split(".")))):
        stats.append(
            dict(
                criterion_id=c,
                **{
                    key: by[c][key]
                    for key in (
                        "positions_with_term",
                        "distinct_texts",
                        "finding_positions",
                        "finding_texts",
                    )
                },
            )
        )
    for name, rows in [
        ("review_template", queue),
        ("mentions", mentions),
        ("references", references),
        ("repeated_texts", repeats),
        ("by_criterion", stats),
    ]:
        if rows:
            write(out / (name + ".csv"), rows, list(rows[0]))
        else:
            (out / (name + ".csv")).write_text("", encoding="utf8")
    result = dict(
        priority_texts=sum(r["priority"] == 1 for r in queue),
        positions=len(seen),
        main_mentions=len(main_events),
        continuation_mentions=len(mentions) - len(main_events),
        distinct_texts=len(groups),
        repeated_groups=sum(len(v) > 1 for v in groups.values()),
        positions_with_term=sum(map(len, groups.values())),
        finding_texts=sum(r["finding_texts"] for r in stats),
        finding_positions=sum(r["finding_positions"] for r in stats),
        scope=Counter(x["scope_hint"] for x in main_events),
        with_name_hint=sum(bool(x["farm_hints"]) for x in main_events),
        reference_check=Counter(x["reference_check"] for x in main_events),
    )
    s = json.dumps(result, indent=2)
    (out / "summary.json").write_text(s, encoding="utf8")
    print(s)
