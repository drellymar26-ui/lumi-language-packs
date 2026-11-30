"""Review-only WN-LMF conversion. Preserve original owner IDs and relation types.
Never promote a source with unmatched institutional counts.
"""
import argparse,collections,gzip,json,pathlib,sqlite3,tempfile,shutil,unicodedata,xml.parsers.expat
from polish_candidate import EXPECTED,FILES,LANDING,LICENSE,discover,download,verify_file,audit_xml
RELATIONS={'SynsetRelation','SenseRelation'}
def discrepancy_report(counts):
    diffs={k:{'published':v,'observed':counts.get(k,0)} for k,v in EXPECTED.items() if counts.get(k,0)!=v}
    if any(k not in RELATIONS for k in diffs):raise ValueError('Core lexical counts mismatch')
    return {'status':'quarantined-count-discrepancy' if diffs else 'quarantined-not-for-release','differences':diffs}
def norm(s):return ' '.join(unicodedata.normalize('NFC',s).split()).lower()
def convert(path,out,*,languages=('pl','pol','pl-PL'),version='5.0',lexicon_id=None,compressed=True,known_empty_entries=(),known_missing_senses=()):
    out=pathlib.Path(out)
    if out.exists():raise ValueError('Output exists')
    db=sqlite3.connect(out)
    try:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript("""
        CREATE TABLE entry(id TEXT PRIMARY KEY,written TEXT NOT NULL,key TEXT NOT NULL,pos TEXT NOT NULL);
        CREATE TABLE synset(id TEXT PRIMARY KEY,ili TEXT,pos TEXT);
        CREATE TABLE sense(id TEXT PRIMARY KEY,entry_id TEXT NOT NULL REFERENCES entry(id),synset_id TEXT NOT NULL REFERENCES synset(id) DEFERRABLE INITIALLY DEFERRED);
        CREATE INDEX sense_synset ON sense(synset_id);
        CREATE INDEX sense_entry ON sense(entry_id);
        CREATE TABLE unresolved_source_sense(id TEXT PRIMARY KEY,entry_id TEXT NOT NULL,synset_id TEXT NOT NULL);
        CREATE TABLE passage(seq INTEGER PRIMARY KEY,owner_kind TEXT NOT NULL,owner_id TEXT NOT NULL,kind TEXT NOT NULL,body TEXT NOT NULL,attrs TEXT NOT NULL);
        CREATE TABLE relation(seq INTEGER PRIMARY KEY,owner_kind TEXT NOT NULL,owner_id TEXT NOT NULL,target TEXT NOT NULL,rel_type TEXT NOT NULL,attrs TEXT NOT NULL);
        """)
        stack=[];entry=None;sense=None;synset=None;capture=None;total=0;lexicons=[];empty_entries=set();missing_senses=set();expected_missing=dict(known_missing_senses)
        parser=xml.parsers.expat.ParserCreate(namespace_separator='}')
        def required(attrs,key):
            val=attrs.get(key,'')
            if not val.strip() or len(val)>4096:raise ValueError('Invalid '+key)
            return val
        def owner():
            if sense:return 'Sense',sense
            if synset:return 'Synset',synset
            if entry:return 'LexicalEntry',entry
            raise ValueError('Unowned lexical record')
        def start(name,attrs):
            nonlocal entry,sense,synset,capture
            tag=name.rsplit('}',1)[-1];stack.append(tag)
            if len(stack)>64 or len(attrs)>128:raise ValueError('XML structural limit')
            if tag=='Lexicon':lexicons.append((attrs.get('id'),attrs.get('language'),attrs.get('version')))
            elif tag=='LexicalEntry':
                if entry or synset:raise ValueError('Nested lexical entry')
                entry=required(attrs,'id')
            elif tag=='Lemma':
                if not entry:raise ValueError('Lemma outside entry')
                if entry in known_empty_entries and attrs.get('writtenForm')=='':
                    written='';empty_entries.add(entry)
                else:written=required(attrs,'writtenForm')
                db.execute('INSERT INTO entry VALUES(?,?,?,?)',(entry,written,norm(written),required(attrs,'partOfSpeech')))
            elif tag=='Sense':
                if not entry or sense:raise ValueError('Invalid sense placement')
                sense=required(attrs,'id')
                target=required(attrs,'synset')
                if expected_missing.get(sense)==target:
                    db.execute('INSERT INTO unresolved_source_sense VALUES(?,?,?)',(sense,entry,target));missing_senses.add((sense,target))
                else:db.execute('INSERT INTO sense VALUES(?,?,?)',(sense,entry,target))
            elif tag=='Synset':
                if entry or synset:raise ValueError('Invalid synset placement')
                synset=required(attrs,'id')
                db.execute('INSERT INTO synset VALUES(?,?,?)',(synset,attrs.get('ili'),attrs.get('partOfSpeech')))
            elif tag in ('Definition','Example'):
                if capture:raise ValueError('Nested passage')
                k,i=owner();capture=[len(stack),k,i,tag,[],0,json.dumps(attrs,ensure_ascii=False,sort_keys=True)]
            elif tag in RELATIONS:
                k,i=owner()
                if (tag=='SenseRelation' and k!='Sense') or (tag=='SynsetRelation' and k!='Synset'):raise ValueError('Unexpected relation owner')
                db.execute('INSERT INTO relation(owner_kind,owner_id,target,rel_type,attrs) VALUES(?,?,?,?,?)',(k,i,required(attrs,'target'),required(attrs,'relType'),json.dumps(attrs,ensure_ascii=False,sort_keys=True)))
        def chars(s):
            if capture:
                capture[5]+=len(s)
                if capture[5]>262144:raise ValueError('Oversize lexical text')
                capture[4].append(s)
        def end(name):
            nonlocal entry,sense,synset,capture
            tag=name.rsplit('}',1)[-1]
            if capture and len(stack)==capture[0]:
                _,k,i,t,text,_,attrs=capture
                db.execute('INSERT INTO passage(owner_kind,owner_id,kind,body,attrs) VALUES(?,?,?,?,?)',(k,i,t,''.join(text),attrs));capture=None
            if tag=='Sense':sense=None
            elif tag=='LexicalEntry':entry=None
            elif tag=='Synset':synset=None
            stack.pop()
        def reject(*args):raise ValueError('XML entity declaration prohibited')
        parser.StartElementHandler=start;parser.EndElementHandler=end;parser.CharacterDataHandler=chars;parser.EntityDeclHandler=reject
        parser.ExternalEntityRefHandler=lambda *args:0
        parser.SetParamEntityParsing(xml.parsers.expat.XML_PARAM_ENTITY_PARSING_NEVER)
        with (gzip.open(path,'rb') if compressed else open(path,'rb')) as f:
            for b in iter(lambda:f.read(1024*1024),b''):
                total+=len(b)
                if total>1024*1024*1024:raise ValueError('Expanded XML too large')
                parser.Parse(b,False)
            parser.Parse(b'',True)
        if missing_senses!=set(known_missing_senses):raise ValueError('Known unresolved senses do not match exact source')
        if any(db.execute('SELECT 1 FROM synset WHERE id=?',(target,)).fetchone() for _,target in missing_senses):raise ValueError('Known missing target now exists')
        if empty_entries!=set(known_empty_entries):raise ValueError('Known empty lexical records do not match exact source')
        if len(lexicons)!=1 or lexicons[0][1] not in languages or lexicons[0][2]!=version or (lexicon_id is not None and lexicons[0][0]!=lexicon_id):raise ValueError('Unexpected lexicon')
        db.executescript('CREATE INDEX entry_exact ON entry(key); CREATE INDEX passage_owner ON passage(owner_kind,owner_id,kind); CREATE INDEX relation_owner ON relation(owner_kind,owner_id); PRAGMA user_version=1;')
        if db.execute('PRAGMA foreign_key_check').fetchone() or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('SQLite integrity or reference mismatch')
        counts={t:db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('entry','synset','sense','passage','relation')}
        result={'counts':counts,'nonsearchable_empty_entry_ids':sorted(empty_entries),'unresolved_source_senses':[{'id':i,'target':t} for i,t in sorted(missing_senses)],'passages':dict(db.execute('SELECT kind,count(*) FROM passage GROUP BY kind')),'relations':dict(db.execute('SELECT owner_kind,count(*) FROM relation GROUP BY owner_kind')),'unresolved_sense_relations':db.execute("SELECT count(*) FROM relation r WHERE r.owner_kind='Sense' AND NOT EXISTS(SELECT 1 FROM sense s WHERE s.id=r.target)").fetchone()[0],'unresolved_synset_relations':db.execute("SELECT count(*) FROM relation r WHERE r.owner_kind='Synset' AND NOT EXISTS(SELECT 1 FROM synset s WHERE s.id=r.target)").fetchone()[0]}
        db.commit();db.close();return result
    except BaseException:
        db.close();out.unlink(missing_ok=True);raise
def acquire_review(out):
    if out.exists():raise ValueError('Output exists')
    out.parent.mkdir(parents=True,exist_ok=True)
    stage=pathlib.Path(tempfile.mkdtemp(prefix='.pl-review-',dir=out.parent))
    try:
        root,rows,item=discover();evidence={}
        for name,md5 in FILES.items():
            r=rows[name];url=root+'/core/bitstreams/'+r['uuid']+'/content'
            if download(url,stage/name,r['sizeBytes'])!=r['sizeBytes']:raise ValueError('Bitstream length mismatch')
            evidence[name]={**verify_file(stage/name,md5,r['sizeBytes']),'url':url}
        download(LICENSE,stage/'license-page.html',1024*1024)
        (stage/'repository-item.json').write_text(json.dumps(item,ensure_ascii=False,indent=2),encoding='utf-8')
        xml=next(n for n in FILES if n.endswith('.gz'))
        audit=audit_xml(stage/xml,strict=False)
        if len(audit['lexicons'])!=1 or audit['lexicons'][0].get('language') not in ('pl','pol','pl-PL') or audit['lexicons'][0].get('version')!='5.0':raise ValueError('Unexpected release')
        report=discrepancy_report(audit['counts'])
        verification=next(n for n in FILES if n.endswith('.txt'))
        print('Original publisher verification text:',flush=True)
        print((stage/verification).read_text(encoding='utf-8',errors='replace')[:8192],flush=True)
        # Keep immutable source evidence regardless of a later conversion failure.
        manifest={'source':LANDING,'license_reference':LICENSE,'version':'5.0','files':evidence,'audit':audit,**report,'release_approved':False}
        (stage/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        stage.rename(out)
        print(json.dumps(manifest,ensure_ascii=False,indent=2),flush=True)
    except BaseException:
        shutil.rmtree(stage,ignore_errors=True);raise
def convert_review(source,out):
    manifest=json.loads((source/'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('release_approved') is not False:raise ValueError('Expected quarantine metadata')
    xml=next(n for n in FILES if n.endswith('.gz'))
    ev=verify_file(source/xml,FILES[xml],50*1024*1024)
    if ev['sha256']!=manifest['files'][xml]['sha256']:raise ValueError('Source SHA mismatch')
    result=convert(source/xml,out/'lexicon.sqlite')
    observed=manifest['audit']['counts']
    expected={'entry':observed['LexicalEntry'],'sense':observed['Sense'],'synset':observed['Synset'],'passage':observed['Definition']+observed['Example'],'relation':observed['SynsetRelation']+observed['SenseRelation']}
    if result['counts']!=expected:raise ValueError('Converted counts differ from original XML')
    if result['passages']!={'Definition':observed['Definition'],'Example':observed['Example']} or result['relations']!={'Synset':observed['SynsetRelation'],'Sense':observed['SenseRelation']}:raise ValueError('Converted typed counts differ')
    result['status']='quarantined-not-for-release';result['source_sha256']=ev['sha256']
    # Database hash is evidence only, no approved native release.
    import hashlib
    h=hashlib.sha256()
    with (out/'lexicon.sqlite').open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    result['database']={'bytes':(out/'lexicon.sqlite').stat().st_size,'sha256':h.hexdigest()}
    (out/'conversion.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['acquire','convert']);p.add_argument('source',type=pathlib.Path);p.add_argument('out',type=pathlib.Path,nargs='?');a=p.parse_args()
    if a.mode=='acquire':acquire_review(a.source)
    else:
        if not a.out:raise ValueError('Output required')
        a.out.mkdir(parents=True,exist_ok=False)
        try:convert_review(a.source,a.out)
        except BaseException:shutil.rmtree(a.out,ignore_errors=True);raise
