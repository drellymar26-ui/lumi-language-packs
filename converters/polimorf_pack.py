#!/usr/bin/env python3
"""Build the Polish grammar pack (schema morph-v1) from PoliMorf 2018-07-22.

Usage: polimorf_pack.py SOURCE.tab.gz OUT_DIR
No network. The caller verifies the SHA-256 of SOURCE before running this.

Source rows: form <TAB> lemma <TAB> tag <TAB> category <TAB> qualifiers.
Kept: common vocabulary (category empty or "nazwa pospolita"), contemporary
forms (no archaic, rare, dialect, vulgar or individual-use qualifier), and the
parts of speech a learner meets in practice sentences. Adjectives keep the
positive degree only. Nothing is rewritten: every kept row is a source row.
"""
import gzip, hashlib, json, pathlib, re, sqlite3, sys

DROP_QUALIFIERS = {'daw.', 'rzad.', 'przest.', 'gwar.', 'wulg.', 'indyw.'}
DROP_CLASSES = {'ppas', 'pact', 'pcon', 'pant', 'pacta', 'ger', 'adjp', 'adja', 'depr', 'cond', 'brev', 'frag', 'praet', 'impt', 'imps'}
KEEP_CATEGORY = {'', 'nazwa pospolita'}


def rows(path):
    with gzip.open(path, 'rt', encoding='utf-8') as handle:
        for line in handle:
            if line.startswith('#') or not line.strip():
                continue
            parts = line.rstrip('\n').split('\t')
            if len(parts) != 5:
                continue
            yield parts


def keep(form, lemma, tag, category, qualifiers):
    pos = tag.split(':', 1)[0]
    if pos in DROP_CLASSES or category not in KEEP_CATEGORY:
        return False
    if any(q.strip() in DROP_QUALIFIERS for q in re.split(r'[|,]', qualifiers) if q.strip()):
        return False
    if pos == 'adj' and not tag.endswith(':pos'):
        return False
    return bool(form.strip() and lemma.strip()) and not re.search(r'[|\n]', form + lemma)


def header(path):
    lines, inside = [], False
    with gzip.open(path, 'rt', encoding='utf-8') as handle:
        for line in handle:
            if line.startswith('#<COPYRIGHT>'):
                inside = True
            elif line.startswith('#</COPYRIGHT>'):
                break
            elif inside:
                lines.append(line.rstrip('\n'))
    if not lines:
        raise SystemExit('Copyright header not found')
    return '\n'.join(lines).strip() + '\n'


def main(source, out):
    out = pathlib.Path(out); out.mkdir(parents=True, exist_ok=True)
    db_path = out / 'lexicon.sqlite'
    if db_path.exists():
        db_path.unlink()
    seen, total, kept = set(), 0, 0
    tags, lemmas, paradigms, index = {}, {}, {}, set()
    for form, lemma, tag, category, qualifiers in rows(source):
        total += 1
        if not keep(form, lemma, tag, category, qualifiers):
            continue
        pos = tag.split(':', 1)[0]
        key = (form, lemma, pos, tag)
        if key in seen:
            continue
        seen.add(key)
        tag_id = tags.setdefault(tag, len(tags) + 1)
        lemma_id = lemmas.setdefault((lemma, pos), len(lemmas) + 1)
        paradigms.setdefault(lemma_id, []).append('%d:%s' % (tag_id, form))
        index.add((form, lemma_id))
        kept += 1
    seen = None
    db = sqlite3.connect(db_path)
    db.executescript('''
PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA page_size=4096;
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE tag(id INTEGER PRIMARY KEY, tag TEXT NOT NULL UNIQUE);
-- forms: "<tag id>:<form>" entries joined by "|" (the first ":" separates the tag id)
CREATE TABLE lemma(id INTEGER PRIMARY KEY, lemma TEXT NOT NULL, pos TEXT NOT NULL, forms TEXT NOT NULL);
CREATE TABLE form_index(form TEXT NOT NULL, lemma_id INTEGER NOT NULL, PRIMARY KEY(form, lemma_id)) WITHOUT ROWID;
''')
    db.executemany('INSERT INTO tag VALUES(?,?)', [(i, t) for t, i in tags.items()])
    db.executemany('INSERT INTO lemma VALUES(?,?,?,?)', [(i, l, p, '|'.join(paradigms[i])) for (l, p), i in lemmas.items()])
    db.executemany('INSERT INTO form_index VALUES(?,?)', sorted(index))
    db.execute('CREATE INDEX lemma_text ON lemma(lemma)')
    meta = {'schema': 'morph-v1', 'source': 'PoliMorf 2018-07-22', 'language': 'pl-PL', 'rows': str(kept),
            'formsEncoding': 'lemma.forms = tagId:form joined by |',
            'filter': 'common vocabulary; contemporary forms; adjectives in the positive degree; no participles, past-tense and imperative verb forms, conditionals, abbreviations'}
    db.executemany('INSERT INTO meta VALUES(?,?)', list(meta.items()))
    db.commit(); db.execute('VACUUM'); db.close()
    (out / 'LICENSE.txt').write_text(header(source), encoding='utf-8')
    (out / 'CITATION.bib').write_text('''@inproceedings{wolinski-etal-2012-polimorf,
  title = "{P}oli{M}orf: a (not so) new open morphological dictionary for {P}olish",
  author = "Woli{\\'n}ski, Marcin and Miłkowski, Marcin and Ogrodniczuk, Maciej and Przepiórkowski, Adam and Szałkiewicz, Łukasz",
  booktitle = "Proceedings of the Eighth International Conference on Language Resources and Evaluation (LREC'12)",
  year = "2012",
  url = "https://aclanthology.org/L12-1107/"
}
''', encoding='utf-8')
    data = db_path.read_bytes()
    stats = {'sourceRows': total, 'keptRows': kept, 'lemmas': len(lemmas), 'tags': len(tags),
             'databaseBytes': len(data), 'databaseSha256': hashlib.sha256(data).hexdigest()}
    (out / 'conversion.json').write_text(json.dumps(stats, indent=2) + '\n')
    print(json.dumps(stats, indent=2))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
