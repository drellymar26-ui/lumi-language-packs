"""Build one release-ready WN-LMF language pack from an already downloaded, SHA-256 verified source archive.

Usage: omw_pack.py KEY ARCHIVE OUTDIR
No network access. The archive is streamed member by member (never extractall) by batch_wordnets.inspect_archive.
"""
import hashlib,json,pathlib,sqlite3,sys,tempfile
import batch_wordnets as bw
from polish_conversion import convert

# key -> (pack id, observed SHA-256 of the published archive, license reading note)
PACKS={
 'es-ES':('es-es-mcr-omw-2.0','d8450d42885cd51f3db39fe64219a7a003eeb432b4caa00428285fe6ab224303'),
 'it-IT':('it-it-multiwordnet-omw-2.0','d329dd3984f3eb19e4ca0cdff22f75ac7edf367c1d3f515d3635ec42825b37bb'),
 'fr-FR':('fr-fr-wolf-omw-2.0','a96a1fd046676313a919156502a2b8e6504b8387ea24a58320534d2c9a7da70a'),
 'zh-CN':('zh-cn-cow-omw-2.0','7d07af60a6ced0cedc4ca114d0b60a796d3f138df0f3be21f6322e53d004e91c'),
 'ja-JP':('ja-jp-jwn-omw-2.0','dd9d1ee444d5877298083706f011fde4159f3e10cfe48b95f1c334a2a385af44'),
 'de-DE':('de-de-odenet-1.4','d55407c48056ab3bc20d14d4d376de1799541fa0c9e34a82617dbb531c67ba2b'),
}
def main(key,archive,out):
    archive=pathlib.Path(archive);out=pathlib.Path(out)
    pack,expected=PACKS[key]
    digest=bw.sha(archive)
    if digest!=expected:raise SystemExit('Source archive differs from the reviewed snapshot: '+digest)
    repo,tag,asset,lexicon,languages,version=bw.SOURCES[key]
    out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        tmp=pathlib.Path(tmp);info=bw.inspect_archive(archive,tmp)
        known_empty=('w917',) if key=='de-DE' else ()
        result=convert(tmp/'source.xml',out/'lexicon.sqlite',languages=languages,version=version,lexicon_id=lexicon,compressed=False,known_empty_entries=known_empty)
        # The original license text, byte for byte, plus the citation file when the source ships one.
        (out/'LICENSE.txt').write_bytes((tmp/info['licenses'][0]['file']).read_bytes())
        for doc in info['docs']:
            if doc['name'].lower().endswith('citation.bib'):(out/'CITATION.bib').write_bytes((tmp/doc['file']).read_bytes())
    db=out/'lexicon.sqlite'
    with sqlite3.connect(db) as con:
        result['nonempty_definitions']=con.execute("SELECT count(*) FROM passage WHERE kind='Definition' AND length(trim(body))>0").fetchone()[0]
        result['nonempty_examples']=con.execute("SELECT count(*) FROM passage WHERE kind='Example' AND length(trim(body))>0").fetchone()[0]
        result['synsets_with_ili']=con.execute("SELECT count(*) FROM synset WHERE ili IS NOT NULL AND ili<>''").fetchone()[0]
    result.update({'pack':pack,'locale':key,'source_sha256':digest,'source_asset':asset,'source_url':'https://github.com/'+repo+'/releases/download/'+tag+'/'+asset,'database':{'bytes':db.stat().st_size,'sha256':bw.sha(db)}})
    (out/'conversion.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':
    main(*sys.argv[1:4])
