"""Read only one newly made level.dat; print status, not username, world name, or seed."""
import gzip, io, struct
def need(x,y):
 if not x:raise ValueError(y)
def sha(v):return hashlib.sha256(v).hexdigest()
def nbt(data):
 f=io.BytesIO(data)
 def read(n):need(0<=n<=len(data),'invalid NBT length');v=f.read(n);need(len(v)==n,'truncated NBT');return v
 def val(s):return struct.unpack('>'+s,read(struct.calcsize('>'+s)))[0]
 def text():return read(val('H')).decode('utf8',errors='replace')
 def get(k,d=0):
  need(d<96,'NBT depth')
  if k in (1,2,3,4,5,6):return val({1:'b',2:'h',3:'i',4:'q',5:'f',6:'d'}[k])
  if k in (7,11,12):return read(val('i')*{7:1,11:4,12:8}[k])
  if k==8:return text()
  if k==9:
   k,n=val('B'),val('i');need(0<=n<=len(data) and (k!=0 or n==0),'NBT invalid list')
   return [get(k,d+1) for _ in range(n)]
  if k==10:
   o={}
   while t:=val('B'):
    name=text();need(name not in o,'duplicate tag');o[name]=get(t,d+1)
   return o
  raise ValueError('unrecognized NBT type')
 need(val('B')==10,'not a compound');text();o=get(10);need(not f.read(1),'trailing NBT');return o

if __name__=='__main__':
 import argparse,json
 from pathlib import Path
 p=argparse.ArgumentParser(description='Read-only corroboration after the operator saved and closed the one authorized client.')
 p.add_argument('world',type=Path,help='Private newly created QA world directory under that instance saves')
 args=p.parse_args(); data_path=args.world/'level.dat'
 need(data_path.is_file() and data_path.stat().st_size>0 and not data_path.is_symlink(),'no regular nonempty level.dat')
 with gzip.open(data_path,'rb') as buf:raw=buf.read(16*1024*1024+1)
 need(len(raw)<=16*1024*1024,'level.dat too large for bounded acceptance reader')
 data=nbt(raw).get('Data',{})
 world=data.get('WorldGenSettings',{})
 overworld=world.get('dimensions',{}).get('minecraft:overworld',{})
 generator=overworld.get('generator',{}).get('type')
 result={'saved_level_dat':True,'level_bytes':data_path.stat().st_size,'minecraft_1_21_1_data_version':data.get('DataVersion')==3955,'survival':data.get('GameType')==0,'cheats_off':data.get('allowCommands')==0,'not_flat_generator':None if generator is None else generator!='minecraft:flat','spawn_region_has_chunks':any(f.stat().st_size>8192 for f in (args.world/'region').glob('*.mca')),'world_metadata_only':True}
 print(json.dumps(result))
 raise SystemExit(0 if all(result[k] for k in ['minecraft_1_21_1_data_version','survival','cheats_off','spawn_region_has_chunks']) and result['not_flat_generator'] is not False else 1)
