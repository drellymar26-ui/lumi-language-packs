"""Quarantine public WN-LMF releases; never promote or publish a dictionary."""
import argparse,hashlib,json,pathlib,re,shutil,tarfile,tempfile,time,urllib.request,urllib.parse,urllib.error,sqlite3,gzip
from polish_conversion import convert,discrepancy_report
from polish_candidate import FILES,LANDING,LICENSE,verify_file,audit_xml,download as clarin_download
# Explicitly sourced release assets; not generic user-controlled network fetches.
SOURCES={
 'es-ES':('omwn/omw-data','v2.0','omw-es-2.0.tar.xz','omw-es',('es',),'2.0'),
 'fr-FR':('omwn/omw-data','v2.0','omw-fr-2.0.tar.xz','omw-fr',('fr',),'2.0'),
 'it-IT':('omwn/omw-data','v2.0','omw-it-2.0.tar.xz','omw-it',('it',),'2.0'),
 'zh-CN':('omwn/omw-data','v2.0','omw-cmn-2.0.tar.xz','omw-cmn',('cmn','cmn-Hans','zh-Hans'),'2.0'),
 'ja-JP':('omwn/omw-data','v2.0','omw-ja-2.0.tar.xz','omw-ja',('ja',),'2.0'),
 'de-DE':('hdaSprachtechnologie/odenet','v1.4','odenet-1.4.tar.xz','odenet',('de',),'1.4'),
 'pl-fallback':('omwn/omw-data','v2.0','omw-pl-2.0.tar.xz','omw-pl',('pl',),'2.0'),
}
HOSTS={'api.github.com','github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'}
CAP=256*1024*1024
def safe_url(url):
    p=urllib.parse.urlsplit(url)
    if p.scheme!='https' or p.hostname not in HOSTS or p.username or p.password or p.port not in (None,443):raise ValueError('Unexpected public asset URL')
    return url
class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return super().redirect_request(req,fp,code,msg,headers,safe_url(newurl))
OPENER=urllib.request.build_opener(Redirect())
def open_url(url):
    return OPENER.open(urllib.request.Request(safe_url(url),headers={'User-Agent':'LUMI lexical QA','Accept-Encoding':'identity'}),timeout=40)
def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def get_release(repo,tag,asset):
    url='https://api.github.com/repos/'+repo+'/releases/tags/'+tag
    with open_url(url) as r:
        data=r.read(4*1048576+1)
    if len(data)>4*1048576:raise ValueError('Metadata size cap')
    release=json.loads(data)
    if release.get('tag_name')!=tag or release.get('draft'):raise ValueError('Unexpected release')
    rows=[x for x in release.get('assets',[]) if x.get('name')==asset]
    if len(rows)!=1:raise ValueError('Expected exactly one matching public asset')
    a=rows[0];size=a.get('size')
    expected='https://github.com/'+repo+'/releases/download/'+tag+'/'+asset
    if a.get('browser_download_url')!=expected or type(size)!=int or not 0<size<=CAP:raise ValueError('Invalid asset metadata')
    digest=a.get('digest')
    if digest and not re.fullmatch(r'sha256:[a-f0-9]{64}',digest):raise ValueError('Unsupported publisher digest')
    return {'asset_id':a['id'],'release_id':release['id'],'tag':tag,'url':expected,'size':size,'digest':digest}
def fetch_asset(meta,path):
    if path.exists():raise ValueError('Destination exists')
    for attempt in range(2):
        try:
            n=0
            with open_url(meta['url']) as r,path.open('xb') as f:
                for b in iter(lambda:r.read(1048576),b''):
                    n+=len(b)
                    if n>meta['size']:raise ValueError('Asset exceeds published size')
                    f.write(b)
            if n!=meta['size']:raise ValueError('Asset length mismatch')
            digest=sha(path)
            if meta['digest'] and meta['digest']!='sha256:'+digest:raise ValueError('Publisher digest mismatch')
            return digest
        except (TimeoutError,urllib.error.URLError,ConnectionError) as e:
            path.unlink(missing_ok=True)
            if isinstance(e,urllib.error.HTTPError) and e.code not in (408,429,500,502,503,504):raise
            if attempt:raise
            time.sleep(2)
def inspect_archive(path,dest):
    """Stream selected regular members only; never use extractall."""
    total=0;seen=set();xml=[];licenses=[];docs=[]
    with tarfile.open(path,'r|xz') as tar:
        for member in tar:
            name=pathlib.PurePosixPath(member.name)
            if name.is_absolute() or '..' in name.parts or '\\' in member.name or member.name in seen:raise ValueError('Unsafe or repeated tar path')
            seen.add(member.name)
            if len(seen)>128:raise ValueError('Too many archive members')
            if member.isdir():continue
            if not member.isfile():raise ValueError('Non-regular tar member')
            total+=member.size
            if member.size<0 or total>1024*1048576:raise ValueError('Archive expansion cap')
            basename=name.name;lower=basename.lower()
            if lower.endswith('.xml'):
                if xml or member.size>768*1048576:raise ValueError('Expected one XML member')
                target=dest/'source.xml';xml.append(member.name)
            elif lower.startswith(('license','licence','copying')):
                if member.size>256*1024:raise ValueError('License size cap')
                target=dest/('license-'+str(len(licenses))+'.txt');licenses.append({'name':member.name,'file':target.name})
            elif lower.startswith(('readme','citation','notice','authors')):
                if member.size>512*1024:raise ValueError('Documentation size cap')
                target=dest/('doc-'+str(len(docs))+'.txt');docs.append({'name':member.name,'file':target.name})
            else:continue
            f=tar.extractfile(member)
            if f is None:raise ValueError('Missing archive member')
            with f,target.open('xb') as out:shutil.copyfileobj(f,out,1048576)
            if target.stat().st_size!=member.size:raise ValueError('Truncated archive member')
    if len(xml)!=1:raise ValueError('XML missing')
    return {'xml_member':xml[0],'licenses':licenses,'docs':docs,'expanded_member_bytes':total}
def acquire(key,out):
    if out.exists():raise ValueError('Output exists')
    out.parent.mkdir(parents=True,exist_ok=True)
    stage=pathlib.Path(tempfile.mkdtemp(prefix='.source-',dir=out.parent))
    try:
        repo,tag,asset,lexicon,languages,version=SOURCES[key]
        meta=get_release(repo,tag,asset)
        archive=stage/asset
        meta['observed_sha256']=fetch_asset(meta,archive)
        extracted=inspect_archive(archive,stage)
        result={'locale':key,'status':'quarantined-not-for-release','release_approved':False,'source':repo,'asset':asset,'metadata':meta,'archive':extracted,'expected_lexicon':lexicon,'expected_language':languages,'expected_version':version}
        (stage/'manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        stage.rename(out)
        print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    except BaseException:shutil.rmtree(stage,ignore_errors=True);raise
def convert_candidate(key,source,out):
    repo,tag,asset,lexicon,languages,version=SOURCES[key]
    manifest=json.loads((source/'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('locale')!=key or manifest.get('release_approved') is not False or sha(source/asset)!=manifest['metadata']['observed_sha256']:raise ValueError('Quarantine source identity mismatch')
    # Re-extract from original verified archive; never trust a modified extracted copy.
    out.mkdir(parents=True,exist_ok=False)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            temp=pathlib.Path(tmp);inspect_archive(source/asset,temp)
            known_empty=()
            if key=='de-DE':
                if manifest['metadata']['observed_sha256']!='d55407c48056ab3bc20d14d4d376de1799541fa0c9e34a82617dbb531c67ba2b':raise ValueError('OdeNet source differs from audited snapshot')
                known_empty=('w917',)
            result=convert(temp/'source.xml',out/'lexicon.sqlite',languages=languages,version=version,lexicon_id=lexicon,compressed=False,known_empty_entries=known_empty)
        db=out/'lexicon.sqlite'
        with sqlite3.connect(db) as con:
            # Coverage includes empty definition count, so absence is explicit.
            result['nonempty_definitions']=con.execute("SELECT count(*) FROM passage WHERE kind='Definition' AND length(trim(body))>0").fetchone()[0]
            result['nonempty_examples']=con.execute("SELECT count(*) FROM passage WHERE kind='Example' AND length(trim(body))>0").fetchone()[0]
            result['distinct_indexed_keys']=con.execute("SELECT count(DISTINCT key) FROM entry WHERE key<>''").fetchone()[0]
            result['lookup_plan']=[x[3] for x in con.execute('EXPLAIN QUERY PLAN SELECT id,written FROM entry WHERE key=? LIMIT 30',('qa',))]
        result.update({'locale':key,'status':'quarantined-not-for-release','release_approved':False,'source_sha256':manifest['metadata']['observed_sha256'],'database':{'bytes':db.stat().st_size,'sha256':sha(db)}})
        (out/'conversion.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    except BaseException:shutil.rmtree(out,ignore_errors=True);raise
def polish_asset(kind,out):
    # Independent files: successful verified XML remains available if companion download fails.
    bitstreams={'xml':('plwordnet-5.0-wn-lmf-1.4.1-2026-10-28.xml.gz','8692a036-a58a-4523-b4d5-29101aa6a401'),'report':('weryfikacja-plwordnet-5.0.txt','acce602a-198b-41de-9a00-3607a4004bd3')}
    name,ident=bitstreams[kind];out.mkdir(parents=True,exist_ok=False)
    try:
        url='https://clarin-pl.eu/server/api/core/bitstreams/'+ident+'/content'
        clarin_download(url,out/name,50*1024*1024)
        evidence=verify_file(out/name,FILES[name],50*1024*1024)
        result={'status':'quarantined-not-for-release','release_approved':False,'source':LANDING,'license_reference':LICENSE,'url':url,'file':name,'evidence':evidence}
        if kind=='xml':
            audit=audit_xml(out/name,strict=False)
            if len(audit['lexicons'])!=1 or audit['lexicons'][0].get('language')!='pl' or audit['lexicons'][0].get('version')!='5.0':raise ValueError('Unexpected plWordNet')
            result['audit']=audit;result['discrepancy']=discrepancy_report(audit['counts'])
        (out/'manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    except BaseException:shutil.rmtree(out,ignore_errors=True);raise
def polish_convert(source,out):
    manifest=json.loads((source/'manifest.json').read_text(encoding='utf-8'))
    name='plwordnet-5.0-wn-lmf-1.4.1-2026-10-28.xml.gz'
    ev=verify_file(source/name,FILES[name],50*1024*1024)
    if ev!=manifest['evidence'] or manifest.get('release_approved') is not False:raise ValueError('Source evidence mismatch')
    out.mkdir(parents=True,exist_ok=False)
    try:
        db=out/'lexicon.sqlite';result=convert(source/name,db)
        c=manifest['audit']['counts'];expected={'entry':c['LexicalEntry'],'synset':c['Synset'],'sense':c['Sense'],'passage':c['Definition']+c['Example'],'relation':c['SenseRelation']+c['SynsetRelation']}
        if result['counts']!=expected:raise ValueError('Source count mismatch')
        result.update({'status':'quarantined-not-for-release','release_approved':False,'source_sha256':ev['sha256'],'database':{'bytes':db.stat().st_size,'sha256':sha(db)}})
        (out/'conversion.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    except BaseException:shutil.rmtree(out,ignore_errors=True);raise
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['acquire','convert','polish-asset','polish-convert']);p.add_argument('key');p.add_argument('source',type=pathlib.Path);p.add_argument('out',type=pathlib.Path,nargs='?');a=p.parse_args()
    if a.mode=='acquire':acquire(a.key,a.source)
    elif a.mode=='convert':convert_candidate(a.key,a.source,a.out)
    elif a.mode=='polish-asset':polish_asset(a.key,a.source)
    else:polish_convert(a.source,a.out)
