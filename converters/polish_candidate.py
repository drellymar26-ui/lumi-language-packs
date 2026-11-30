"""Acquire and structurally audit public plWordNet 5.0 WN-LMF; never publish or install."""
import argparse,collections,gzip,hashlib,json,pathlib,re,shutil,sys,tempfile,urllib.request,urllib.parse,urllib.error,xml.parsers.expat,time
ITEM='03558429-491c-4d41-bf6c-58c60ec45407'
LANDING='https://clarin-pl.eu/dspace/items/'+ITEM
LICENSE='https://clarin-pl.eu/license/plwordnet'
HOSTS={'clarin-pl.eu','www.clarin-pl.eu','nowa.clarin-pl.eu'}
ROOTS=('https://clarin-pl.eu/server/api','https://clarin-pl.eu/dspace/server/api','https://nowa.clarin-pl.eu/server/api')
FILES={'plwordnet-5.0-wn-lmf-1.4.1-2026-10-28.xml.gz':'b40058412c7c8eb2596d172db1da55e1','weryfikacja-plwordnet-5.0.txt':'cafec999ecbf78377e342d471cc14894'}
EXPECTED={'LexicalEntry':196528,'Sense':297734,'Synset':231449,'Definition':152923,'Example':230196,'SynsetRelation':787725,'SenseRelation':262076}
UUID=re.compile(r'^[a-f0-9-]{36}$')
def safe_url(url):
    p=urllib.parse.urlsplit(url)
    if p.scheme!='https' or p.hostname not in HOSTS or p.username or p.password or p.port not in (None,443):raise ValueError('Unexpected repository URL')
    return url
class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return super().redirect_request(req,fp,code,msg,headers,safe_url(newurl))
OPENER=urllib.request.build_opener(Redirect())
def open_url(url):
    return OPENER.open(urllib.request.Request(safe_url(url),headers={'User-Agent':'LUMI lexical resource audit/1.0','Accept-Encoding':'identity'}),timeout=30)
def get_json(url):
    with open_url(url) as r:
        data=r.read(2*1024*1024+1)
        if len(data)>2*1024*1024:raise ValueError('Oversize repository metadata')
    return json.loads(data)
def select_bitstreams(rows):
    result={}
    for name,md5 in FILES.items():
        hits=[r for r in rows if r.get('name')==name]
        if len(hits)!=1:raise ValueError('Expected one repository bitstream: '+name)
        r=hits[0];checksum=r.get('checkSum') or {};size=r.get('sizeBytes')
        if not UUID.fullmatch(str(r.get('uuid',''))) or checksum.get('checkSumAlgorithm','').upper()!='MD5' or checksum.get('value','').lower()!=md5 or not isinstance(size,int) or not 0<size<=50*1024*1024:raise ValueError('Bitstream metadata does not match published checksum: '+name)
        result[name]=r
    return result
def discover():
    failures=[]
    for root in ROOTS:
        try:
            item=get_json(root+'/core/items/'+ITEM)
            if item.get('uuid')!=ITEM:raise ValueError('Unexpected item UUID')
            data=get_json(root+'/core/items/'+ITEM+'/bundles?size=100')
            bundles=data['_embedded']['bundles']
            originals=[x for x in bundles if x.get('name')=='ORIGINAL']
            if len(originals)!=1 or not UUID.fullmatch(str(originals[0].get('uuid',''))):raise ValueError('No unique ORIGINAL bundle')
            rows=get_json(root+'/core/bundles/'+originals[0]['uuid']+'/bitstreams?size=100')['_embedded']['bitstreams']
            return root,select_bitstreams(rows),item
        except Exception as e:
            failures.append(root+': '+str(e));print('Repository discovery failed: '+failures[-1],flush=True)
    raise ValueError('Public repository metadata inaccessible; do not guess download URL: '+'; '.join(failures))
def verify_file(path,expected_md5,max_bytes):
    m=hashlib.md5();s=hashlib.sha256();n=0
    with pathlib.Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):
            n+=len(b)
            if n>max_bytes:raise ValueError('File exceeds approved size')
            m.update(b);s.update(b)
    if m.hexdigest()!=expected_md5:raise ValueError('Published MD5 checksum mismatch')
    return {'bytes':n,'md5':m.hexdigest(),'sha256':s.hexdigest()}
def download(url,path,cap):
    if path.exists():raise ValueError('Download destination exists')
    for attempt in range(3):
        n=0
        try:
            print('Download attempt '+str(attempt+1)+' '+url,flush=True)
            with open_url(url) as r,path.open('xb') as f:
                for b in iter(lambda:r.read(1024*1024),b''):
                    n+=len(b)
                    if n>cap:raise ValueError('Download exceeds size bound')
                    f.write(b)
            return n
        except (TimeoutError,urllib.error.URLError,ConnectionError) as e:
            path.unlink(missing_ok=True)
            if isinstance(e,urllib.error.HTTPError) and e.code not in (408,429,500,502,503,504):raise
            if attempt==2:raise
            print('Transient download failure: '+str(e),flush=True)
            time.sleep(2*(attempt+1))
def audit_xml(path,strict=True):
    counts=collections.Counter();pos=collections.Counter();lexicons=[];ili=0;depth=0;total=0
    p=xml.parsers.expat.ParserCreate(namespace_separator='}')
    def start(name,attrs):
        nonlocal ili,depth
        depth+=1
        if depth>64 or len(attrs)>128:raise ValueError('XML structural limit')
        tag=name.rsplit('}',1)[-1];counts[tag]+=1
        if tag=='Lexicon':
            lexicons.append({k:attrs[k] for k in ('id','label','language','version','license','url','citation') if k in attrs})
            if len(lexicons)>16:raise ValueError('Too many lexicons')
        if tag=='Lemma':pos[attrs.get('partOfSpeech','missing')]+=1
        if tag=='Synset' and attrs.get('ili','').strip() not in ('','in','none','None'):ili+=1
    def end(name):
        nonlocal depth
        depth-=1
    def reject(*args):raise ValueError('XML entity declaration prohibited')
    p.StartElementHandler=start;p.EndElementHandler=end;p.EntityDeclHandler=reject
    p.ExternalEntityRefHandler=lambda *args:0
    p.SetParamEntityParsing(xml.parsers.expat.XML_PARAM_ENTITY_PARSING_NEVER)
    with gzip.open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):
            total+=len(b)
            if total>1024*1024*1024:raise ValueError('Expanded XML exceeds 1 GiB')
            p.Parse(b,False)
        p.Parse(b'',True)
    result={'counts':dict(counts),'lemma_pos':dict(pos),'nonempty_ili':ili,'lexicons':lexicons,'xml_bytes':total}
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    if strict:
        if len(lexicons)!=1 or lexicons[0].get('language') not in ('pl','pol','pl-PL') or lexicons[0].get('version')!='5.0':raise ValueError('Unexpected lexicon language or version')
        if any(counts[k]!=v for k,v in EXPECTED.items()):raise ValueError('Published structural counts mismatch')
    return result
def acquire(out):
    if out.exists():raise ValueError('Output already exists')
    out.parent.mkdir(parents=True,exist_ok=True);stage=pathlib.Path(tempfile.mkdtemp(prefix='.plwordnet-',dir=out.parent))
    try:
        root,rows,item=discover();evidence={}
        for name,md5 in FILES.items():
            r=rows[name];url=root+'/core/bitstreams/'+r['uuid']+'/content'
            print('Acquiring '+name+' from '+url,flush=True)
            n=download(url,stage/name,r['sizeBytes'])
            if n!=r['sizeBytes']:raise ValueError('Bitstream length mismatch')
            evidence[name]={**verify_file(stage/name,md5,r['sizeBytes']),'url':url}
        # Preserve original license page and repository metadata for review; no claim of release-specific rights approval.
        download(LICENSE,stage/'license-page.html',1024*1024)
        (stage/'repository-item.json').write_text(json.dumps(item,ensure_ascii=False,indent=2),encoding='utf-8')
        xml=next(n for n in FILES if n.endswith('.gz'))
        audit=audit_xml(stage/xml)
        manifest={'status':'quarantined-not-for-release','source':LANDING,'version':'5.0','locale':'pl-PL','files':evidence,'audit':audit,'license_reference':LICENSE,'note':'Original source archive only. Release-specific terms, mappings, examples and native conversion require review.'}
        (stage/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        if out.exists():raise ValueError('Output appeared')
        stage.rename(out);print(json.dumps(manifest,ensure_ascii=False,indent=2),flush=True)
    except BaseException:
        shutil.rmtree(stage,ignore_errors=True);raise
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('out',type=pathlib.Path);acquire(p.parse_args().out)
