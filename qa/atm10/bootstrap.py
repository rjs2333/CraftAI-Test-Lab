"""Download or verify only pinned official prep sources. Does not launch the game."""
import hashlib,json,pathlib,shutil,subprocess,sys,zipfile
R=pathlib.Path.cwd(); rt=R/'runtime'; (rt/'metadata').mkdir(parents=True,exist_ok=True); (R/'archive').mkdir(exist_ok=True)
V='neoforge-21.1.268'
def hash(p,algo):
 with p.open('rb') as f:return hashlib.file_digest(f,algo).hexdigest()
def get(p, urls, digest, algo, size=None):
 if p.exists():
  assert p.is_file() and (size is None or p.stat().st_size==size) and hash(p,algo)==digest, 'Existing pinned file mismatched'
  return p
 p.parent.mkdir(parents=True,exist_ok=True); q=p.with_name(p.name+'.part')
 for url in urls:
  rc=subprocess.run(['curl','-fsS','-L','--proto','=https','--proto-redir','=https','--connect-timeout','15','--max-time','180','--retry','1','--output',str(q),url]).returncode
  if rc==0 and (size is None or q.stat().st_size==size) and hash(q,algo)==digest:
   q.replace(p);return p
  q.unlink(missing_ok=True)
 raise RuntimeError('Could not obtain an exact official source file; do not substitute mirrors or another version: '+p.name)
pack=get(R/'archive/All-the-Mods-10-8.7.zip', ['https://www.curseforge.com/api/v1/mods/925200/files/10130060/download','https://mediafilez.forgecdn.net/files/10130/60/All-the-Mods-10-8.7.zip'], '3eaae2c40ba2305f6892761f01ea66866fdd193edc4611c187514e26b2d41cce','sha256',206514552)
installer=get(rt/(V+'-installer.jar'), ['https://maven.neoforged.net/releases/net/neoforged/neoforge/21.1.268/'+V+'-installer.jar'], '6e9da1f350ab34b303ebdec2d446389bd176632d84b61f7ba52eb5a80086c8ff','sha256',6992416)
moj='467f556e32880aa59b8eb2d209e83d96202cf94a'
mc=get(rt/'metadata/1.21.1.json', ['https://piston-meta.mojang.com/v1/packages/'+moj+'/1.21.1.json'], moj,'sha1')
d=json.loads(mc.read_bytes());assert d['id']=='1.21.1' and d['javaVersion']['majorVersion']==21 and d['assetIndex']['sha1']=='c1feca4b523888876f22164a64feb377e463085f'
obj=d['downloads']['client_mappings'];assert obj['url'].startswith('https://piston-data.mojang.com/v1/objects/')
get(rt/'libraries/net/minecraft/client/1.21.1-20240808.144430/client-1.21.1-20240808.144430-mappings.txt',[obj['url']],obj['sha1'],'sha1',obj['size'])
shutil.copyfile(mc,rt/'minecraft-1.21.1.json')
with zipfile.ZipFile(installer) as z:
 assert z.testzip() is None
 for name in ('version.json','install_profile.json'):
  body=z.read(name);(rt/'metadata'/name).write_bytes(body);(rt/(V+'-installer-'+name)).write_bytes(body)
for f in ('run_locked_processors.py','make_launch_plan.py'):
 shutil.copyfile(pathlib.Path(__file__).resolve().with_name(f),rt/f)
print('Pinned official source ZIP, Mojang descriptor, mappings, and NeoForge installer validated.')
