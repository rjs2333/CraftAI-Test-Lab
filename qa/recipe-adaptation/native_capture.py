#!/usr/bin/env python3
"""Keyless proof adapter. Never sends a model request or serializes a real world identity."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import uuid

import admission as acontext
import binding as b
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mekanism"))
from verify_save import saved_counts, unique_json


def extract(rows,parent,s,lane,run,backend=b.PROTECTED):
    b.need(re.fullmatch(r"[a-f0-9]{16}",run) and
           [e["type"] for e in rows]==["launch","route_read","recipe","read_only_saved"],"incomplete_read_only_native_trace")
    launch,route,recipe,saved=(e["receipt"] for e in rows)
    name="craftai-learning-"+run
    b.need(launch=={"version":"21.1.267","id":run,"world":name},"wrong_native_launch")
    b.need(b.keys(route,"stamp","rows","powered","output_clear","stocks")
           and b.keys(recipe,"stamp","source","definition") and recipe["source"]=="EFFECTIVE_EXACT"
           and b.keys(saved,"stamp","parent_sha256","world","body","product","insertions","model_called")
           and saved["parent_sha256"]==parent and saved["world"]==name and saved["product"]==b.TARGET
           and b.integer(saved["insertions"],0,0) and saved["model_called"] is False,"not_a_bound_read_only_save")
    stamp=route["stamp"]
    b.need(b.keys(stamp,"scope","recipeEpoch","tick") and stamp==recipe["stamp"]==saved["stamp"],
           "split_tick_or_recipe_generation")
    identity=stamp["scope"]
    b.need(b.keys(identity,"launch","world","dimension","trial","at","block","instance","recipient")
           and identity["launch"]==run and identity["dimension"]=="minecraft:overworld" and identity["block"]==b.MACHINE_TYPE
           and identity["recipient"]==saved["body"] and b.keys(identity["at"],"x","y","z")
           and all(b.integer(v,-30_000_000,30_000_000) for v in identity["at"].values()),"foreign_native_workcell")
    for key in ("world","trial","instance","recipient"):
        b.need(type(identity[key]) is str and str(uuid.UUID(identity[key]))==identity[key], "foreign_native_workcell")
    chosen=next((r for r in route["rows"] if r.get("status")=="effective_exact"),None)
    b.need(chosen is not None and recipe["definition"]=={"id":chosen["recipe_id"],"operation":"mekanism:enriching",
           "input":chosen["input_id"],"consume":chosen["consume"],"output":chosen["output"],"produce":chosen["yield"]},
           "definition_does_not_match_current_route")
    x={"backend":backend,"source":"native-server-read-verified-by-save",
       "parent_sha256":parent,"call_id":b.local_id(s,lane,backend),"identity_sha256":b.sha(b.canonical(identity)),
       "native_tick":stamp["tick"],"recipe_epoch":stamp["recipeEpoch"],"neoforge":"21.1.267",
       "physical":{k:route[k] for k in ("powered","output_clear","stocks")},"rows":route["rows"]}
    return x,uuid.UUID(saved["body"]),name


def actual_sample(game,parent,s,lane,run,backend=b.PROTECTED):
    log=game/"craftai-live.jsonl"
    b.need(log.is_file() and not log.is_symlink() and 0<log.stat().st_size<30_000,"missing_bounded_native_capture")
    rows=[json.loads(line,object_pairs_hook=unique_json) for line in log.read_text().splitlines()]
    x,body,name=extract(rows,parent,s,lane,run,backend)
    world=game/"saves"/name
    b.need([p.name for p in world.parent.iterdir()]==[name],"unexpected_native_world")
    need_stock={b.OLD:1,b.NEW:1,b.TARGET:0}
    b.need({i:saved_counts(world,body,i) for i in need_stock}==need_stock,"native_save_was_not_read_only_for_inventory")
    save=world/"playerdata"/(str(body)+".dat")
    x|={"save_sha256":b.sha(save.read_bytes()),"read_only_save":True}
    return b.check_sample(x,s,lane,parent,backend)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase",choices=("ingress","capture","join"))
    p.add_argument("--calls",required=True,type=Path)
    p.add_argument("--sha",required=True)
    p.add_argument("--lane",choices=b.LANES)
    p.add_argument("--launch")
    p.add_argument("--game",type=Path)
    p.add_argument("--proof",type=Path,nargs=2)
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    if os.getenv("GITHUB_EVENT_NAME")=="push":
        s,backend=acontext.rehearsal(os.environ,"middle"),b.REHEARSAL
    else:
        s,backend=acontext.protected_middle(os.environ),b.PROTECTED
    calls=b.check_first(b.read(a.calls,a.sha),s,backend)
    if a.phase=="ingress":
        return
    b.need(a.out is not None,"missing_native_output")
    if a.phase=="capture":
        b.need(a.game is not None and a.lane is not None and a.launch is not None,"missing_native_capture")
        b.write(a.out,actual_sample(a.game,a.sha,s,a.lane,a.launch,backend))
    else:
        b.need(a.proof is not None,"missing_native_pair")
        print(b.write(a.out,b.pack(s,calls,[b.read(path) for path in a.proof],backend)))


if __name__=="__main__":
    try:
        main()
    except (b.InvalidFixture,OSError,ValueError,TypeError,KeyError,RecursionError):
        raise SystemExit("REJECTED unverified read-only native receipt") from None
