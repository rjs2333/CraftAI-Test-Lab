#!/usr/bin/env python3
import collections, concurrent.futures, hashlib, json, os, pathlib, re, time, urllib.parse, urllib.request
r = pathlib.Path.cwd() / 'runtime'
meta = r / 'metadata'
ev = pathlib.Path.cwd() / 'evidence'
vanilla = json.loads((meta/'1.21.1.json').read_text())
neo = json.loads((meta/'version.json').read_text())
ninst = json.loads((meta/'install_profile.json').read_text())
allowed_hosts = {'piston-data.mojang.com','piston-meta.mojang.com','launcher.mojang.com','resources.download.minecraft.net','libraries.minecraft.net','maven.neoforged.net'}
assert vanilla['id']=='1.21.1' and neo['id']=='neoforge-21.1.268' and neo['inheritsFrom']=='1.21.1'

def valid_url(url):
    p=urllib.parse.urlsplit(url)
    assert p.scheme=='https' and p.hostname in allowed_hosts and not p.username and not p.password

def fsha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha1').hexdigest()

def secure_rel(path):
    p=pathlib.PurePosixPath(path)
    assert not p.is_absolute() and '..' not in p.parts and '\\' not in path and '\0' not in path
    return p

def get(spec):
    dst, url, sha, size = spec
    assert dst.resolve()==dst
    valid_url(url)
    assert re.fullmatch(r'[a-f0-9]{40}',sha)
    if dst.exists():
        if fsha(dst)==sha and dst.stat().st_size==size: return ('verified-in-new-run',size)
        return ('FAIL-stage-existing-file-differs',0)
    dst.parent.mkdir(parents=True,exist_ok=True)
    tmp=dst.with_name(dst.name+'.part')
    errors=[]
    for attempt in range(3):
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'Minecraft private ATM10 integrity verifier/1.0','Accept-Encoding':'identity'})
            with urllib.request.urlopen(req,timeout=25) as ref,tmp.open('wb') as out:
                valid_url(ref.geturl()); assert ref.status == 200
                h=hashlib.sha1();total=0
                while data:=ref.read(262144):
                    total+=len(data)
                    if total>size: raise ValueError('unexpected-size')
                    h.update(data);out.write(data)
            if total!=size or h.hexdigest()!=sha:
                raise ValueError('sha1-or-size-mismatch')
            tmp.replace(dst)
            return ('fresh-and-verified',total)
        except Exception as e:
            tmp.unlink(missing_ok=True); errors.append(f'{type(e).__name__} {getattr(e,"code","")}')
            time.sleep(.25*(attempt+1))
    return ('FAIL-'+';'.join(errors),0)

index = vanilla['assetIndex']
index_f=r/'assets'/'indexes'/(index['id']+'.json')
result=get((index_f,index['url'],index['sha1'],index['size']))
assert not result[0].startswith('FAIL'),result
assets={}
for n,x in json.loads(index_f.read_text())['objects'].items():
    digest=x['hash']; size=x['size']; key=(r/'assets'/'objects'/digest[:2]/digest)
    attrs=(key,f'https://resources.download.minecraft.net/{digest[:2]}/{digest}',digest,size)
    assert key not in assets or assets[key]==attrs
    assets[key]=attrs
assert len(assets)==3890,len(assets)

def allow(row):
    rules=row.get('rules',[])
    ok=not rules
    for rule in rules:
        os=rule.get('os',{})
        if os.get('name','linux')!='linux' or os.get('arch','x86_64') not in ('x86_64','amd64'):continue
        if rule.get('features'):continue
        ok=rule['action']=='allow'
    return ok

libs={}
# All developer-specified NeoForge installer/artifact libraries; all allowed Linux Mojang classes/natives.
for row in (*[x for x in vanilla['libraries'] if allow(x)],*neo['libraries'],*ninst['libraries']):
    x=row['downloads']['artifact']
    dest=r/'libraries'/secure_rel(x['path'])
    # Some official sources mirror byte-identical paths. Hash disagreement is a blocker.
    if dest in libs:
        assert libs[dest][2:]==(x['sha1'],x['size']),(dest,libs[dest][2:],x['sha1'],x['size'])
    else:
        libs[dest]=(dest,x['url'],x['sha1'],x['size'])
game=vanilla['downloads']['client']
assert game['sha1']=='30c73b1c5da787909b2f73340419fdf13b9def88'
client=r/'versions'/'1.21.1'/'1.21.1.jar'
libs[client]=(client,game['url'],game['sha1'],game['size'])
client.parent.mkdir(parents=True,exist_ok=True)
for version_id,src in [('1.21.1','1.21.1.json'),('neoforge-21.1.268','version.json')]:
    f=r/'versions'/version_id/(version_id+'.json');f.parent.mkdir(parents=True,exist_ok=True)
    f.write_bytes((meta/src).read_bytes())
summary={}
for category, tasks, workers in (('libraries-and-client',libs,6),('assets',assets,16)):
    totals=collections.Counter();byte_count=0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool, (ev/(category+'.jsonl')).open('a') as log:
        work={pool.submit(get,x):x[0] for x in tasks.values()}
        for n,f in enumerate(concurrent.futures.as_completed(work),1):
            path = str(work[f].relative_to(r))
            ans,bs=f.result()
            failed=ans.startswith('FAIL')
            totals['failed' if failed else 'verified']+=1
            byte_count+=bs
            print(json.dumps(dict(path=path,outcome=ans,bytes=bs)),file=log,flush=True)
            if n%100==0 or n==len(tasks) or failed:
                print(category,n,len(tasks),dict(totals),byte_count,path if failed else '',flush=True)
    summary[category]={'requested':len(tasks),'verified':totals['verified'],'failed':totals['failed'],'bytes':byte_count}
summary['generated_client_jar_exists']=(r/'libraries'/'net'/'neoforged'/'neoforge'/'21.1.268'/'neoforge-21.1.268-client.jar').exists()
summary['installer_was_not_run']=True
summary['game_was_not_launched']=True
(ev/'runtime-receipt.json').write_text(json.dumps(summary,indent=2))
print(json.dumps(summary),flush=True)
assert all(summary[k]['failed']==0 for k in ('libraries-and-client','assets'))
