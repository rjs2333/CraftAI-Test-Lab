#!/usr/bin/env python3
"""Run published NeoForge client processors on locally checksum-pinned inputs.
Does not launch Minecraft. Mojmaps network processor is replaced only by the
pre-installed byte-for-byte Mojang artifact, with its official SHA1 read back.
"""
import hashlib, json, pathlib, re, subprocess, zipfile
R=pathlib.Path(__file__).resolve().parent
L=R/"libraries"
V="neoforge-21.1.268"
I=R/(V+"-installer.jar")
PROFILE=json.loads((R/(V+"-installer-install_profile.json")).read_bytes())
BASE=json.loads((R/"minecraft-1.21.1.json").read_bytes())
def sha(p,want):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha1").hexdigest()==want
def sha256(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def artifact(coordinate):
    coord,sep,ext=coordinate.partition("@")
    if not sep:ext="jar"
    group,name,version,*classifier=coord.split(":")
    filename=f"{name}-{version}"+("-"+classifier[0] if classifier else "")+f".{ext}"
    return L/group.replace(".","/")/name/version/filename
def proc_class(jar):
    with zipfile.ZipFile(jar) as z:
        content=z.read("META-INF/MANIFEST.MF").decode().replace("\r\n ","").replace("\n ","")
    match=re.search(r"(?m)^Main-Class: ([^\r\n]+)",content)
    if not match: raise RuntimeError(f"Missing Main-Class {jar}")
    return match.group(1)
def local_artifact(meta,dest):
    if not dest.is_file() or dest.stat().st_size!=meta["size"] or not sha(dest,meta["sha1"]):
        raise RuntimeError(f"Missing/invalid input {dest}")
dest=R/"versions/1.21.1/1.21.1.jar"
local_artifact(BASE["downloads"]["client"],dest)
data={"ROOT":str(R),"INSTALLER":str(I),"SIDE":"client","MINECRAFT_JAR":str(dest)}
for k,a in PROFILE["data"].items():
    v=a["client"]
    if v.startswith("[") and v.endswith("]"): v=str(artifact(v[1:-1]))
    elif v.startswith("'") and v.endswith("'"): v=v[1:-1]
    elif v.startswith("/data/"):
        with zipfile.ZipFile(I) as z: payload=z.read(v[1:])
        q=R/"processor-inputs"/pathlib.Path(v).name
        q.parent.mkdir(exist_ok=True);q.write_bytes(payload);v=str(q)
    data[k]=v
checks={x["name"]:x["downloads"]["artifact"] for x in PROFILE["libraries"]}
procs=[x for x in PROFILE["processors"] if "client" in x.get("sides",["client"])]
wait={}
for x in procs:
    for dep in dict.fromkeys([x["jar"]]+x["classpath"]):
        p=artifact(dep)
        try:local_artifact(checks[dep],p)
        except RuntimeError:
            wait[dep]=checks[dep]["url"]
try: local_artifact(checks["net.neoforged:neoform:1.21.1-20240808.144430@zip"],artifact("net.neoforged:neoform:1.21.1-20240808.144430@zip"))
except RuntimeError: wait["neoform"]="neoform exact ZIP missing"
local_artifact(BASE["downloads"]["client_mappings"],pathlib.Path(data["MOJMAPS"]))
if wait: raise SystemExit(json.dumps(wait,indent=2))
def replace(v):
    if v.startswith("[") and v.endswith("]"): return str(artifact(v[1:-1]))
    return re.sub(r"\{([A-Z_]+)\}",lambda m:data[m.group(1)],v)
outs={"MCP_DATA":["MAPPINGS"],"DOWNLOAD_MOJMAPS":["MOJMAPS"],"MERGE_MAPPING":["MERGED_MAPPINGS"],
      "jarsplitter":["MC_SLIM","MC_EXTRA"],"AutoRenamingTool":["MC_SRG"],"binarypatcher":["PATCHED"]}
receipt=R/"processors.receipt.json"
results=[]
for n,x in enumerate(procs,1):
    cp=list(dict.fromkeys([x["jar"]]+x["classpath"]))
    jar=artifact(x["jar"])
    mapped=[replace(y) for y in x["args"]]
    task=mapped[1] if mapped[0]=="--task" else x["jar"].split(":")[1]
    paths=[pathlib.Path(data[u]) for u in outs[task]]
    for p in paths: p.parent.mkdir(parents=True,exist_ok=True)
    logfile=R/f"processor-{n:02d}-{task}.log"
    entry={"processor":task,"main_class":proc_class(jar),"log":str(logfile)}
    if task=="DOWNLOAD_MOJMAPS":
        logfile.write_text("No network substitution. Official Mojang artifact already verified by exact expected SHA1 and size.\n")
        entry["returncode"]=0; entry["official_prepinned_input"]=True
    else:
        cmd=["java","-Xmx1500m","-cp",":".join(str(artifact(dep)) for dep in cp),entry["main_class"],*mapped]
        with logfile.open("wb") as f:
            f.write(("argv: "+json.dumps(cmd)+"\n").encode());f.flush()
            proc=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,cwd=R,check=False,timeout=180)
        entry["returncode"]=proc.returncode
    entry["outputs"]=[{"file":str(p),"bytes":p.stat().st_size,"sha256":sha256(p)} for p in paths if p.is_file()]
    results.append(entry);receipt.write_text(json.dumps(results,indent=2)+"\n")
    if entry["returncode"] or len(entry["outputs"])!=len(paths):
        raise SystemExit(f"{task}: Failed. See {logfile}")
    print(f"{task}: OK",flush=True)
for kind in ("PATCHED","MC_EXTRA","MC_SRG"):
    with zipfile.ZipFile(data[kind]) as z:
        if z.testzip() is not None: raise RuntimeError(kind+" archive CRC failed")
print("All official client processors acknowledged; patched/extra/SRG archive CRC verified.")
