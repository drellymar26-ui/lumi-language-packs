"""Quarantined WordNet 3.0 conversion. Never extract or execute archive content."""
import argparse,hashlib,json,pathlib,re,shutil,sqlite3,tarfile,tempfile,unicodedata
SOURCE='https://wordnetcode.princeton.edu/3.0/WordNet-3.0.tar.gz'
EXPECTED={'noun':82115,'verb':13767,'adj':18156,'adv':3621}
KINDS={'noun':{'n'},'verb':{'v'},'adj':{'a','s'},'adv':{'r'}}
SENSE_POS={'1':'noun','2':'verb','3':'adj','4':'adv','5':'adj'}
EXPECTED_SENSES={'noun':146312,'verb':25047,'adj':30002,'adv':5580}
OBSERVED_ARCHIVE_SHA='640db279c949a88f61f851dd54ebbb22d003f8b90b85267042ef85a3781d3a52'
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def normalize(word):
    return ' '.join(unicodedata.normalize('NFC',word).replace('_',' ').split()).lower()
def synset(line,pos):
    left,sep,gloss=line.partition('|');fields=left.split()
    if not sep or not gloss.strip() or len(fields)<5 or not re.fullmatch(r'\d{8}',fields[0]) or fields[2] not in KINDS[pos] or not re.fullmatch(r'[0-9a-fA-F]{2}',fields[3]):raise ValueError('Malformed '+pos+' record')
    count=int(fields[3],16)
    if count<1 or len(fields)<5+2*count:raise ValueError('Malformed lexical word count')
    words=[]
    for i in range(count):
        term,lex_id=fields[4+2*i:6+2*i]
        if not term or not re.fullmatch(r'[0-9a-fA-F]',lex_id):raise ValueError('Malformed lexical entry')
        display=re.sub(r'\((?:a|p|ip)\)$','',term) if pos=='adj' else term
        key=normalize(display)
        if not key:raise ValueError('Empty lemma')
        words.append((term,lex_id,key))
    return pos+':'+fields[0],fields[2],gloss.strip(),words
def convert(archive,out,fixture=False):
    archive=pathlib.Path(archive);out=pathlib.Path(out)
    if not archive.is_file() or not 1<=archive.stat().st_size<=30*1024*1024 or out.exists():raise ValueError('Invalid input or existing output')
    archive_hash=sha(archive)
    if not fixture and archive_hash!=OBSERVED_ARCHIVE_SHA:raise ValueError('Source differs from reviewed observed archive')
    out.parent.mkdir(parents=True,exist_ok=True);stage=pathlib.Path(tempfile.mkdtemp(prefix='.lexicon-',dir=out.parent))
    counts={};license_bytes=None;seen=set();total=0;members=0;seen_sense=False
    try:
        with sqlite3.connect(stage/'lexicon.sqlite') as db:
            db.execute('PRAGMA foreign_keys=ON')
            db.executescript('CREATE TABLE synset(id TEXT PRIMARY KEY,pos TEXT NOT NULL,gloss TEXT NOT NULL); CREATE TABLE lemma(synset_id TEXT NOT NULL REFERENCES synset(id),ordinal INTEGER NOT NULL,raw TEXT NOT NULL,lex_id TEXT NOT NULL,key TEXT NOT NULL,PRIMARY KEY(synset_id,ordinal)); CREATE TABLE sense_index(sense_key TEXT PRIMARY KEY,synset_id TEXT NOT NULL REFERENCES synset(id) DEFERRABLE INITIALLY DEFERRED,key TEXT NOT NULL,rank INTEGER NOT NULL,tag_count INTEGER NOT NULL); CREATE INDEX sense_parent ON sense_index(synset_id);')
            with tarfile.open(archive,'r|gz') as tar:
                for m in tar:
                    members+=1;total+=max(0,m.size)
                    if members>20000 or total>150*1024*1024:raise ValueError('Archive scan exceeds limits')
                    if m.name=='WordNet-3.0/LICENSE':
                        if not m.isfile() or m.size>65536 or license_bytes is not None:raise ValueError('Invalid license member')
                        license_bytes=tar.extractfile(m).read();continue
                    if m.name=='WordNet-3.0/dict/index.sense':
                        if seen_sense or not m.isfile() or not 1<=m.size<=25*1024*1024:raise ValueError('Invalid or duplicate sense index')
                        seen_sense=True
                        for raw in tar.extractfile(m):
                            if len(raw)>4096:raise ValueError('Oversize sense index record')
                            fields=raw.decode('ascii').split()
                            if len(fields)!=4:raise ValueError('Malformed sense index record')
                            sense_key,offset,rank,tag_count=fields
                            lemma,sep,rest=sense_key.partition('%')
                            kind=rest.split(':')[0]
                            if not sep or not lemma or kind not in SENSE_POS or not re.fullmatch(r'\d{8}',offset) or not rank.isdigit() or int(rank)<1 or not tag_count.isdigit():raise ValueError('Malformed sense index fields')
                            db.execute('INSERT INTO sense_index VALUES(?,?,?,?,?)',(sense_key,SENSE_POS[kind]+':'+offset,normalize(lemma),int(rank),int(tag_count)))
                        continue
                    match=re.fullmatch(r'WordNet-3\.0/dict/data\.(noun|verb|adj|adv)',m.name)
                    if not match:continue
                    pos=match[1]
                    if not m.isfile() or not 1<=m.size<=25*1024*1024 or pos in seen:raise ValueError('Invalid or duplicate data member')
                    seen.add(pos);n=0
                    for raw in tar.extractfile(m):
                        if len(raw)>16384:raise ValueError('Oversize record')
                        line=raw.decode('ascii').rstrip('\r\n')
                        if not line.strip() or line.startswith(' '):continue
                        ident,kind,gloss,words=synset(line,pos)
                        db.execute('INSERT INTO synset VALUES(?,?,?)',(ident,kind,gloss))
                        db.executemany('INSERT INTO lemma VALUES(?,?,?,?,?)',[(ident,i,*word) for i,word in enumerate(words)])
                        n+=1
                    counts[pos]=n
            print('Archive scan completed: '+str(counts),flush=True)
            if seen!=set(EXPECTED) or not license_bytes or not seen_sense:raise ValueError('Missing official data, sense index or LICENSE')
            if b'Princeton University' not in license_bytes or b'WordNet 3.0' not in license_bytes:raise ValueError('Unexpected license; review required')
            if not fixture and counts!=EXPECTED:raise ValueError('Official synset counts mismatch: '+str(counts))
            print('Building and checking lexical indexes',flush=True)
            db.execute('CREATE INDEX lemma_exact ON lemma(key,synset_id)')
            tally={'synsets':db.execute('SELECT count(*) FROM synset').fetchone()[0],'lemma_rows':db.execute('SELECT count(*) FROM lemma').fetchone()[0],'unique_normalized_lemmas':db.execute('SELECT count(DISTINCT key) FROM lemma').fetchone()[0]}
            db.execute('CREATE INDEX sense_exact ON sense_index(key,synset_id)')
            tally['normalized_pairs']=db.execute('SELECT count(*) FROM (SELECT DISTINCT synset_id,key FROM lemma)').fetchone()[0]
            tally['indexed_senses']=db.execute('SELECT count(*) FROM sense_index').fetchone()[0]
            tally['original_variant_rows']=tally['lemma_rows']-tally['normalized_pairs']
            index_counts=dict(db.execute("SELECT substr(synset_id,1,instr(synset_id,':')-1),count(*) FROM sense_index GROUP BY 1"))
            if db.execute('SELECT synset_id,key FROM sense_index EXCEPT SELECT synset_id,key FROM lemma LIMIT 1').fetchone() or db.execute('SELECT synset_id,key FROM lemma EXCEPT SELECT synset_id,key FROM sense_index LIMIT 1').fetchone():raise ValueError('Official sense index and original data do not reconcile')
            if not fixture and (tally['normalized_pairs']!=206941 or tally['indexed_senses']!=206941 or index_counts!=EXPECTED_SENSES or tally['lemma_rows']!=206978):raise ValueError('Reviewed archive count mismatch: '+str(tally))
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute('PRAGMA foreign_key_check').fetchone():raise ValueError('Invalid SQLite index')
            db.execute('PRAGMA user_version=1')
        (stage/'LICENSE.txt').write_bytes(license_bytes)
        metadata={'format':'lumi-lexicon-candidate-v1','status':'qa-fixture-not-for-release' if fixture else 'quarantined-not-for-release','locale':'en-US','source':'Princeton WordNet','version':'3.0','source_url':SOURCE,'source_archive_sha256':archive_hash,'counts':tally,'counts_by_pos':counts,'indexed_senses_by_pos':index_counts,'fields':['raw lemma variants','normalized exact key','part of speech','synset ID','verbatim gloss','official sense key','sense rank','tag count'],'omitted':['semantic pointers','morphology exceptions','translations','audio'],'license_notice':'Original LICENSE.txt accompanies modified database. No institutional endorsement implied.','files':{name:{'sha256':sha(stage/name),'bytes':(stage/name).stat().st_size} for name in ['lexicon.sqlite','LICENSE.txt']}}
        (stage/'manifest.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        if out.exists():raise ValueError('Output appeared during conversion')
        stage.rename(out);return metadata
    except BaseException:
        shutil.rmtree(stage,ignore_errors=True);raise
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('archive',type=pathlib.Path);parser.add_argument('out',type=pathlib.Path)
    args=parser.parse_args();print(json.dumps(convert(args.archive,args.out),indent=2))
