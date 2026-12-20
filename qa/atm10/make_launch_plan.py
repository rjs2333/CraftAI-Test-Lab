#!/usr/bin/env python3
"""Emit a local launch argv plan; does not launch a client or alter a world."""
import argparse, hashlib, json, pathlib, zipfile
R=pathlib.Path(__file__).resolve().parent
L=R/"libraries"
base=json.loads((R/"minecraft-1.21.1.json").read_bytes())
nf=json.loads((R/"neoforge-21.1.268-installer-version.json").read_bytes())
ap=argparse.ArgumentParser()
ap.add_argument("--require-local",action="store_true",help="Validate installed files before writing final ready plan")
args=ap.parse_args()
def permitted(item):
    if not item.get("rules"):
        return True
    action=False
    for rule in item["rules"]:
        cond=rule.get("os",{})
        if cond.get("name") not in (None,"linux") or cond.get("arch") not in (None,"x86_64","amd64"): continue
        if rule.get("features"): continue
        action=rule["action"]=="allow"
    return action
def coords(x):
    s=x["name"].split(":")
    return tuple(s[:2]+s[3:])
libs={}
for metadata in (base,nf):
    for lib in metadata["libraries"]:
        if not permitted(lib): continue
        if lib["name"].endswith("linux-aarch_64"): continue
        if artifact:=lib.get("downloads",{}).get("artifact"): libs[coords(lib)]=artifact
def av(meta,k):
    out=[]
    for token in meta["arguments"][k]:
        if isinstance(token,str): out.append(token)
        elif permitted(token): out.extend(token["value"] if isinstance(token["value"],list) else [token["value"]])
    return out
vanilla=R/"versions/neoforge-21.1.268/neoforge-21.1.268.jar"
patched=L/"net/neoforged/neoforge/21.1.268/neoforge-21.1.268-client.jar"
extra=L/"net/minecraft/client/1.21.1-20240808.144430/client-1.21.1-20240808.144430-extra.jar"
univ=L/"net/neoforged/neoforge/21.1.268/neoforge-21.1.268-universal.jar"
logartifact=base["logging"]["client"]["file"]
logpath=R/"assets/log_configs"/logartifact["id"]
if args.require_local:
    missing=[]
    for a in [*libs.values(), *([{"path":str(logpath),"sha1":logartifact["sha1"],"size":logartifact["size"]}] if logpath.is_file() else [])]:
        p=L/a["path"]
        if not p.is_file() or p.stat().st_size!=a["size"]:
            missing.append(str(p)); continue
        with p.open("rb") as f:
            if hashlib.file_digest(f,"sha1").hexdigest()!=a["sha1"]: missing.append(str(p)+" SHA1 mismatch")
    for p in (extra,patched,univ):
        if not p.is_file():missing.append(str(p))
        else:
            with zipfile.ZipFile(p) as z:
                if z.testzip() is not None:missing.append(str(p)+" CRC mismatch")
    if not vanilla.is_file():missing.append(str(vanilla))
    if not (R/"assets/indexes/17.json").is_file(): missing.append("Mojang asset index 17 is absent")
    if missing: raise SystemExit("\n".join(missing))
ctx={
    "version_name":nf["id"],"version_type":"release","launcher_name":"agent-isolated-calibration","launcher_version":"1",
    "assets_root":str(R/"assets"),"assets_index_name":base["assetIndex"]["id"],
    "library_directory":str(L),"classpath_separator":":",
    "classpath":":".join([str(L/a["path"]) for a in libs.values()]+[str(vanilla)])
}
jvm=av(base,"jvm")+av(nf,"jvm")
if logpath.is_file():
    jvm.append(base["logging"]["client"]["argument"].replace("${path}",str(logpath)))
out={
  "main_class":nf["mainClass"], "jvm":jvm, "game":av(base,"game")+av(nf,"game"),
  "context":ctx,
  "required_dynamic_context":["natives_directory","auth_player_name","game_directory","auth_uuid","auth_access_token","clientid","auth_xuid","user_type"],
  "required_generated":{"patched_client":str(patched),"client_extra":str(extra),"neo_universal":str(univ)},
  "libraries":list(libs.values()),"local_validation_passed":args.require_local,
  "official_log_config_present":logpath.is_file(),
  "notes":["The client JAR remains original on -cp (official NeoForge ignoreList ignores base JAR package there); Loader discovers extra/patched/universal through fml coordinates and libraryDirectory.","No client was launched. Java VM memory, loopback display and disposable world are caller bindings. Do not use a production profile."]
}
(R/("launch-plan.ready.json" if args.require_local else "launch-plan.template.json")).write_text(json.dumps(out,indent=2)+"\n")
print(f"libraries={len(libs)} jvm={len(out['jvm'])} game={len(out['game'])} ready={args.require_local}")
