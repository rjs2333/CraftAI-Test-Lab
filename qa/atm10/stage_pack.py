#!/usr/bin/env python3
import collections, concurrent.futures, hashlib, json, os, pathlib, re, shutil, stat, time, urllib.parse, urllib.request, zipfile
root = pathlib.Path.cwd()
game = root / 'stock-game'
evidence = root / 'evidence'
archive = root / 'archive' / 'All-the-Mods-10-8.7.zip'
source = pathlib.Path(__file__).resolve().parent
assert hashlib.file_digest(archive.open('rb'), 'sha256').hexdigest() == '3eaae2c40ba2305f6892761f01ea66866fdd193edc4611c187514e26b2d41cce'
old = json.loads((source/'official-file-pins.json').read_text())
with zipfile.ZipFile(archive) as a:
    assert a.testzip() is None
    m = json.loads(a.read('manifest.json'))
    assert (m['name'],m['version'],m['minecraft']['version'],m['minecraft']['modLoaders']) == ('All the Mods 10','8.7','1.21.1',[{'id':'neoforge-21.1.268','primary':True}])
    manifest = {(v['projectID'],v['fileID']) for v in m['files'] if v['required']}
    prior = {(v['projectID'],v['fileID']) for v in old}
    assert len(old) == len(prior) == len(m['files']) == len(manifest) == 498
    assert manifest == prior
    game.mkdir(exist_ok=True)
    assert game.resolve() == game and not game.is_symlink()
    overrides = {}
    for z in a.infolist():
        token = m['overrides'] + '/'
        if not z.filename.startswith(token) or z.is_dir(): continue
        name = z.filename[len(token):]
        rel = pathlib.PurePosixPath(name)
        assert not rel.is_absolute() and '..' not in rel.parts and '\\' not in name and '\0' not in name and name not in overrides
        assert stat.S_IFMT((z.external_attr >> 16) & 0xffff) in (0, stat.S_IFREG), name
        target = game.joinpath(*rel.parts)
        assert target.resolve() == target
        overrides[name] = (z.file_size, z.CRC)
        if target.exists():
            with a.open(z) as src, target.open('rb') as dst:
                assert hashlib.file_digest(src,'sha256').hexdigest() == hashlib.file_digest(dst,'sha256').hexdigest(), name
        else:
            target.parent.mkdir(parents=True,exist_ok=True)
            with a.open(z) as src, target.open('xb') as dst: shutil.copyfileobj(src,dst)
    assert sum(n.endswith('.jar') for n in overrides)==1
    (evidence/'manifest.json').write_text(json.dumps(m,indent=2))
    (evidence/'stock-override-files.json').write_text(json.dumps(overrides,indent=2))

targets = {}
for v in old:
    name = v['name']; folder = v['directory']
    assert pathlib.PurePosixPath(name).name == name and pathlib.PureWindowsPath(name).name == name
    assert folder in {'mods','shaderpacks','resourcepacks'}, folder
    assert re.fullmatch(r'[a-f0-9]{64}',v['sha256'])
    rel = folder + '/' + name
    assert rel not in targets and rel not in overrides, rel
    targets[rel]=v

def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def one(item):
    rel,v=item
    out=game/rel
    want=v['sha256']
    size=v['fileLength']
    if out.exists():
        if not out.is_symlink() and out.stat().st_size==size and digest(out)==want:
            return rel,'verified earlier within this new run',size
        return rel,'FAIL existing fresh-run file differs; no overwrite',0
    out.parent.mkdir(parents=True,exist_ok=True)
    p=out.with_name(out.name+'.download')
    i=v['fileID']
    segment=f'/files/{i//1000}/{i%1000:03d}/{urllib.parse.quote(v["name"],safe="")}'
    attempt_errors=[]
    for attempt in range(2):
        for host in ('mediafilez.forgecdn.net','edge.forgecdn.net'):
            try:
                req=urllib.request.Request('https://'+host+segment,headers={'User-Agent':'Minecraft private ATM10 verifier/1.0','Accept-Encoding':'identity'})
                with urllib.request.urlopen(req,timeout=35) as response, p.open('wb') as writer:
                    status=response.status
                    if status!=200: raise ValueError('expected full HTTP 200')
                    parsed=urllib.parse.urlsplit(response.geturl())
                    assert parsed.scheme=='https' and parsed.hostname in ('mediafilez.forgecdn.net','edge.forgecdn.net','media.forgecdn.net')
                    total=0; h=hashlib.sha256()
                    while b:=response.read(262144):
                        total+=len(b)
                        if total>size: raise ValueError('asset exceeds pinned size')
                        writer.write(b);h.update(b)
                if total!=size or h.hexdigest()!=want: raise ValueError('asset digest/size mismatch')
                p.replace(out)
                return rel,'fresh CDN HTTP 200 and exact historical SHA-256',total
            except Exception as e:
                p.unlink(missing_ok=True)
                attempt_errors.append(f'{type(e).__name__} {getattr(e,"code","")}')
        time.sleep(.25*(attempt+1))
    return rel,'FAIL '+', '.join(attempt_errors),0

counts=collections.Counter(); bytes_read=0
with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool, (evidence/'mod-stage.jsonl').open('a') as log:
    futures=[pool.submit(one,item) for item in targets.items()]
    for n,f in enumerate(concurrent.futures.as_completed(futures),1):
        rel,statstr,size=f.result()
        counts['failed' if statstr.startswith('FAIL') else 'verified']+=1
        bytes_read+=size
        print(json.dumps(dict(file=rel,result=statstr,bytes=size)),file=log,flush=True)
        if n%50==0 or n==len(targets) or statstr.startswith('FAIL'):
            print(n,len(targets),dict(counts),bytes_read,rel if statstr.startswith('FAIL') else '',flush=True)
jars=sorted(str(p.relative_to(game)) for p in (game/'mods').glob('*.jar'))
expected=sorted([p for p in overrides if p.startswith('mods/') and p.endswith('.jar')]+[p for p in targets if p.startswith('mods/') and p.endswith('.jar')])
rec={'stock_pack_sha256':'3eaae2c40ba2305f6892761f01ea66866fdd193edc4611c187514e26b2d41cce','official_manifest_pairs_match_historical_lock':498,'verified_file_count':counts['verified'],'failures':counts['failed'],'fetched_or_verified_bytes':bytes_read,'override_files':len(overrides),'expected_stock_client_JARs':len(expected),'actual_stock_client_JARs':len(jars),'stock_jars_missing':sorted(set(expected)-set(jars)),'stock_jars_unexpected':sorted(set(jars)-set(expected)),'project_extensions_were_not_activated':True,'java_not_started':True}
(evidence/'stock-pack-receipt.json').write_text(json.dumps(rec,indent=2))
print(json.dumps(rec),flush=True)
assert counts['verified']==498 and jars==expected
