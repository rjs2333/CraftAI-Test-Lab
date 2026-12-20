"""Serialize only explicitly whitelisted, public-safe evidence. No game or account files."""
import datetime,json,os,pathlib,re,shutil,sys,time
R=pathlib.Path(os.environ['ATM_QA_DIR']);pub=R/'public-proof';pub.mkdir(exist_ok=True);local=R/'evidence'
phase=sys.argv[1]
def js(p):return json.loads(p.read_text())
def info():
 attrs={}
 for l in pathlib.Path('/proc/meminfo').read_text().splitlines():
  k,_,v=l.partition(':')
  if k in ('MemTotal','MemAvailable','SwapTotal'):attrs[k+'_KiB']=int(v.split()[0])
 attrs['cpu_logical']=os.cpu_count()
 attrs['disk_free_bytes']=shutil.disk_usage(R).free
 p=pathlib.Path('/sys/fs/cgroup')
 attrs['cgroup_memory_events']=dict((k,int(v)) for k,v in (l.split() for l in (p/'memory.events').read_text().splitlines())) if (p/'memory.events').is_file() else None
 attrs['cgroup_memory_max']=(p/'memory.max').read_text().strip() if (p/'memory.max').is_file() else None
 return attrs
row={'phase':phase,'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'resources':info(),'game_started':False,'title_menu_verified':False,'world_created':False}
if phase=='preflight':
 # Match only known OpenGL output metadata; do not upload raw commands or environment.
 text=(local/'glxinfo.txt').read_text()
 for field,prefix in [('display','name of display:'),('renderer','OpenGL renderer string:'),('opengl_core','OpenGL core profile version string:')]:
  row[field]=next((line.partition(':')[2].strip() for line in text.splitlines() if line.startswith(prefix)),None)
 assert row['renderer'] and 'llvmpipe' in row['renderer'].lower()
 version=re.match(r'^(\d+)\.(\d+)',row['opengl_core'] or '')
 assert version and tuple(map(int,version.groups())) >= (3,2)
if phase=='pack':
 d=js(local/'stock-pack-receipt.json');assert d['verified_file_count']==498 and d['failures']==0 and d['actual_stock_client_JARs']==494
 row['pack']={k:d[k] for k in ('stock_pack_sha256','verified_file_count','override_files','actual_stock_client_JARs','failures')}
if phase=='runtime':
 d=js(local/'runtime-receipt.json')
 assert d['assets']['verified']==3890 and d['libraries-and-client']['verified']==115
 row['assets']=d['assets'];row['runtime_files']=d['libraries-and-client']
if phase=='prepared':
 d=js(R/'runtime/processors.receipt.json')
 assert len(d)==6 and all(p['returncode']==0 and p['outputs'] for p in d)
 plan=js(R/'runtime/launch-plan.ready.json')
 assert plan['local_validation_passed'] and len(plan['libraries'])==91
 assert not (R/'stock-game/saves').exists()
 row['processor_outputs']=[{k:d[k] for k in ('processor','returncode')}|{'files':[{'name':pathlib.Path(a['file']).name,'bytes':a['bytes'],'sha256':a['sha256']} for a in d['outputs']]} for d in d]
 row['classpath_count']=len(plan['libraries'])
 row['status']='PREPARATION_PASSED_GAME_NOT_RUN'
 row['game_blocker']='No entitled interactive Microsoft sign-in on this runner. Full-game launch intentionally out of scope.'
with (pub/'phases.ndjson').open('a') as f:f.write(json.dumps(row,sort_keys=True)+'\n')
(pub/'latest.json').write_text(json.dumps(row,indent=2)+'\n')
summary=os.getenv('GITHUB_STEP_SUMMARY')
if summary:
 with open(summary,'a') as f: print(f"- `{row['utc']}` — **{phase}**. "+(row.get('status','Official artifact preparation only.')),file=f)
print('ATM10 QA phase '+phase,flush=True)
