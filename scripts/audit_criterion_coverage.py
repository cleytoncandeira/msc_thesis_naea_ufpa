"""Audit coverage against the observed RTRS inventory. Never infer compliance."""
import csv
import json
import re
import sys
from pathlib import Path
from collections import Counter, defaultdict

inventory = [f'{p}.{i}' for p, n in enumerate([3,5,4,5,11], 1) for i in range(1,n+1)]
pattern = re.compile(r'(?<![\w.,])(?:(criterio|critério|criterion|indicador|indicator)\s*[:#-]?\s*)?([1-5]\s*\.\s*\d{1,2})(?:\.\d{1,2})?(?!\w|[.,]\d)', re.I)

def read(root, name):
    with (root / (name+'.csv')).open(encoding='utf-8-sig', newline='') as f:
        yield from csv.DictReader(f)

def save(out, name, headers, rows):
    with (out / name).open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(headers.split())
        writer.writerows(rows)

def main(root):
    docs = {r['document_id']:r for r in read(root,'documents')}
    ids = {d:set() for d in docs}
    for r in read(root,'criterion_evidence'):
        ids[r['document_id']].add(r['criterion_id'])
    if any(len(ids[d]) != int(r['unique_criterion_ids']) for d,r in docs.items()):
        raise ValueError('Inconsistent documents and evidence')
    gaps = {d:[i for i in inventory if i not in s] for d,s in ids.items()}
    hits = defaultdict(set)
    snippets = []
    pages = root/'pages.jsonl'
    seen = set()
    performance = set()
    blocks = []
    active = {}
    counts = Counter()
    previous = {}
    if pages.exists():
        with pages.open(encoding='utf-8-sig') as f:
            for line in f:
                page = json.loads(line)
                d, num = page['document_id'], page['page_number']
                if (d,num) in seen or page['document_sha256'] != docs[d]['document_sha256']:
                    raise ValueError('Duplicate or inconsistent page')
                seen.add((d,num))
                if num <= previous.get(d, 0):
                    raise ValueError('Expected ascending page numbers per document')
                previous[d] = num
                for text in page['text'].splitlines():
                    # Spanish performance tables may have a principle in the left column.
                    # Only accept complete ordered series. Exclude subsequent modules.
                    if re.search(r'principio\s+criterios\s+desempeño del solicitante', text, re.I):
                        counts[d] += 1
                        active[d] = []
                    if d in active:
                        if re.search(r'Requerimientos para grupos|Requisitos RTRS EU RED|Módulo RTRS', text, re.I):
                            del active[d]
                        else:
                            series = active[d]
                            expected = inventory[len(series)]
                            if expected in text.split():
                                series.append((d, num, expected, 'ordered_spanish_table', 'unvalidated', text.strip()))
                                if len(series) == len(inventory):
                                    for row in series:
                                        blocks.append((*row, counts[d]))
                                        if row[2] in gaps[d]:
                                            hits[d].add(row[2])
                                            snippets.append(row)
                                    del active[d]
                            continue
                    if not gaps[d]:
                        continue
                    if re.search(r'princ[ií]pio\s+crit[eé]rio\s+desempenho|principle\s+criterion\s+performance|principio\s+criterio\s+desempeño', text, re.I):
                        performance.add(d)
                    for m in pattern.finditer(text):
                        code = ''.join(m[2].split())
                        if code not in gaps[d]:
                            continue
                        prefix = text[:m.start()].strip(' |\t•-')
                        if not m[1] and (d not in performance or prefix or not re.search(r'[a-zA-ZÀ-ÿ]{3}',text[m.end():])):
                            continue
                        kind = 'label' if m[1] else 'after_performance_header'
                        hits[d].add(code)
                        snippets.append((d,num,code,kind,'unvalidated',text[max(0,m.start()-60):m.end()+180]))
        if len(seen) != sum(int(r['processed_pages']) for r in docs.values()):
            raise ValueError('Incomplete pages.jsonl')
    out = root/'coverage'
    out.mkdir(exist_ok=True)
    save(out,'documents_coverage.csv','document_id path original_count absent_from_original supplemental_unvalidated',
         ((d,docs[d]['document_path'],len(ids[d]),' '.join(gaps[d]),' '.join(i for i in gaps[d] if i in hits[d]))
          for d in sorted(docs,key=lambda k:len(ids[k]))))
    save(out,'supplemental.csv','document_id page criterion_id match status excerpt',snippets)
    save(out,'spanish_blocks.csv','document_id page criterion_id match status excerpt block',blocks)
    summary = dict(complete_spanish_blocks=len(blocks)//len(inventory), documents=len(docs), original_pairs=sum(map(len,ids.values())),
                   original_distribution=dict(Counter(map(len,ids.values()))),
                   observed_inventory=inventory, pages_scanned=len(seen),
                   supplemental_pairs_unvalidated=sum(map(len,hits.values())) if seen else None,
                   zero_docs_with_hits=sum(not ids[d] and bool(hits[d]) for d in docs) if seen else None)
    report = json.dumps(summary,indent=2)
    (out/'summary.json').write_text(report,encoding='utf-8')
    print(report)

if __name__ == '__main__':
    main(Path(sys.argv[1]))
