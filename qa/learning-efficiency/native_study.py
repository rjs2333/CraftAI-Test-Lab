#!/usr/bin/env python3
"""Build a bounded snapshot triad after one real idle Minecraft client's clean exit."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import uuid

import study

REPO="rjs2333/CraftAI-Test-Lab"
WORKFLOW=".github/workflows/craftai-learning-efficiency.yml"
NOTEBOOK_WORKFLOW=".github/workflows/craftai-learning-notebook.yml"
LOCATOR_WORKFLOW=".github/workflows/craftai-learning-locator-seam.yml"
VERSION="craftai-same-world-learning-triad/v1"
KEYS=("APPROVED_PRIMARY_KEY","APPROVED_PRIMARY_URL","APPROVED_PRIMARY_MODEL","OPERATOR_LEARNING_RUN_GRANT",
      "MINEAI_LEARNING_RUN_GRANT","MINEAI_API_KEY","MINEAI_BACKUP_API_KEY","MINEAI_PROTECTED_RUN_GRANT",
      "MINEAI_RECIPE_RUN_GRANT","OPERATOR_RECIPE_RUN_GRANT","OPENAI_API_KEY","ANTHROPIC_API_KEY",
      "CHECK_KEY","CHECK_URL","CHECK_MODEL","OPERATOR_NOTEBOOK_RUN_GRANT","MINEAI_NOTEBOOK_RUN_GRANT",
      "OPERATOR_LOCATOR_RUN_GRANT","MINEAI_LOCATOR_RUN_GRANT")


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def scope(job,e=None):
    e=os.environ if e is None else e
    commit=e.get("GITHUB_SHA","")
    run=e.get("GITHUB_RUN_ID","")
    workflows={"efficiency":WORKFLOW,"notebook":NOTEBOOK_WORKFLOW,"locator-seam":LOCATOR_WORKFLOW}
    selected=[x for x,path in workflows.items() if e.get("GITHUB_WORKFLOW_REF")==f"{REPO}/{path}@refs/heads/main"]
    need(len(selected)==1,"wrong_learning_workflow")
    profile=selected[0]
    workflow=workflows[profile]
    need(e.get("GITHUB_ACTIONS")=="true" and e.get("RUNNER_ENVIRONMENT")=="github-hosted"
         and e.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and e.get("GITHUB_REPOSITORY")==REPO
         and e.get("GITHUB_REF")=="refs/heads/main" and e.get("GITHUB_WORKFLOW_REF")==f"{REPO}/{workflow}@refs/heads/main"
         and e.get("GITHUB_JOB")==job and e.get("GITHUB_RUN_ATTEMPT")=="1" and e.get("OPERATOR_APPROVAL_GATE")=="success"
         and e.get("RUNNER_DEBUG")!="1" and e.get("GITHUB_WORKFLOW_SHA")==commit==e.get("APPROVED_REVIEWED_SHA")
         and re.fullmatch(r"[a-f0-9]{40}",commit) and re.fullmatch(r"[1-9][0-9]{0,19}",run),"wrong_learning_workflow")
    if job=="middle":
        need(not any(x in e for x in KEYS),"provider_alias_in_game")
    elif profile=="locator-seam":
        need(e.get("OPERATOR_LOCATOR_BUDGET_APPROVED")=="true" and e.get("OPERATOR_LOCATOR_RUN_GRANT")==f"{run}:{commit}"
             and not any(k in e for k in ("OPERATOR_LEARNING_RUN_GRANT","MINEAI_LEARNING_RUN_GRANT",
                    "OPERATOR_NOTEBOOK_RUN_GRANT","MINEAI_NOTEBOOK_RUN_GRANT")),"separate_locator_grant_required")
    elif profile=="notebook":
        need(e.get("OPERATOR_NOTEBOOK_BUDGET_APPROVED")=="true" and e.get("OPERATOR_NOTEBOOK_RUN_GRANT")==f"{run}:{commit}"
             and not any(k in e for k in ("OPERATOR_LEARNING_RUN_GRANT","MINEAI_LEARNING_RUN_GRANT")),"separate_notebook_grant_required")
    else:
        need(e.get("OPERATOR_LEARNING_BUDGET_APPROVED")=="true" and e.get("OPERATOR_LEARNING_RUN_GRANT")==f"{run}:{commit}",
             "separate_learning_grant_required")
    result={"repo":REPO,"commit":commit,"run":run,"attempt":1,"schema":VERSION}
    return result|{"profile":profile} if profile!="efficiency" else result


def unique(pairs):
    x=dict(pairs)
    need(len(x)==len(pairs),"duplicate_proof_fields")
    return x


def encoded(obj):
    return (json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode("ascii")


def rows_for(route,target,inputs):
    return [{"input_id":i,"status":"effective_exact","recipe_id":route["recipe_id"],"consume":route["consume"],
             "yield":route["yield"],"output":target} if i==route["input_id"] else {"input_id":i,"status":"no_match"}
            for i in inputs]


def redact(rows,launch_id,s):
    """No access to NBT in this function. Capture must additionally verify the real on-disk save."""
    need(re.fullmatch(r"[a-f0-9]{16}",launch_id) and [r["type"] for r in rows]==
         ["launch","route_read","recipe","learn_capture","learn_capture","learn_capture","learning_saved"],"missing_complete_native_triad")
    name="craftai-learning-"+launch_id
    need(rows[0]["receipt"]=={"version":"21.1.267","id":launch_id,"world":name},"wrong_native_launch")
    snaps=[r["receipt"] for r in rows[3:6]]
    saved=rows[-1]["receipt"]
    need(saved["world"]==name and saved["parent_sha256"]==study.sha(s) and saved["model_called"] is False
         and type(saved["insertions"]) is int and saved["insertions"]==0,"not_the_bound_read_only_save")
    stamps=[r["stamp"] for r in snaps]
    private=stamps[0]["scope"]
    need(private["launch"]==launch_id and private["recipient"]==saved["body"]
         and private["block"]=="mekanism:enrichment_chamber" and private["dimension"]=="minecraft:overworld"
         and all(t["scope"]==private for t in stamps) and saved["stamp"]==stamps[-1],"not_same_native_world_station_recipient")
    for field in ("world","instance","trial","recipient"):
        need(str(uuid.UUID(private[field]))==private[field],"invalid_native_identity")
    ticks=[t["tick"] for t in stamps]
    need(all(type(i) is int and 0<i<2**53 for i in ticks) and sorted(set(ticks))==ticks
         and [t["recipeEpoch"] for t in stamps]==[0,0,1] and all(type(t["recipeEpoch"]) is int for t in stamps),
         "missing_actual_ordered_reload")
    f=study.frozen()
    inputs=sorted(x["input_id"] for x in f["effective"])
    observations=[]
    for i,(arm,raw) in enumerate(zip(study.ARMS,snaps)):
        gen=int(i==2)
        effective=f["effective"][gen]
        need(raw["arm"]==arm and raw["powered"] is True and raw["output_clear"] is True
             and raw["stocks"]=={key:1 for key in inputs} and all(type(n) is int for n in raw["stocks"].values())
             and raw["rows"]==rows_for(effective,f["fixture"]["target"],inputs),"fixture_context_or_current_recipe_drifted")
        observations.append({"arm":arm,"tick":ticks[i],"generation":gen,"powered":raw["powered"],"output_clear":raw["output_clear"],
                             "stocks":raw["stocks"],"rows":raw["rows"]})
    return {"scope":s,"source":"native_same_world_read_after_close","identity_sha256":study.sha(private),
            "fixture":f["fixture"],"observations":observations},name,uuid.UUID(saved["body"])


def capture(game,launch_id,s):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mekanism"))
    from verify_save import nbt,saved_counts
    raw=game/"craftai-live.jsonl"
    need(raw.is_file() and not raw.is_symlink() and 0<raw.stat().st_size<32000,"unavailable_native_trace")
    result,name,body=redact([json.loads(l,object_pairs_hook=unique) for l in raw.read_text().splitlines()],launch_id,s)
    world=game/"saves"/name
    need([x.name for x in world.parent.iterdir()]==[name],"not_exactly_one_test_world")
    generator=nbt(world/"level.dat")["Data"]["WorldGenSettings"]["dimensions"]["minecraft:overworld"]["generator"]
    need(generator["type"]=="minecraft:flat","not_verified_superflat")
    for item,expected in {"minecraft:iron_ore":1,"minecraft:iron_nugget":1,"mekanism:dust_iron":0}.items():
        need(saved_counts(world,body,item)==expected,"native_read_only_inventory_failed")
    result["verified_native_save"]=True
    return result


def decode(raw,s):
    need(0<len(raw)<=6144,"bad_snapshot_size")
    x=json.loads(raw,object_pairs_hook=unique)
    need(encoded(x)==raw and x["scope"]==s and type(x["scope"]["attempt"]) is int
         and x["source"]=="native_same_world_read_after_close" and x["verified_native_save"] is True
         and re.fullmatch(r"[a-f0-9]{64}",x["identity_sha256"]),"bad_snapshot_scope_or_save")
    need(set(x)=={"scope","source","identity_sha256","fixture","observations","verified_native_save"},"bad_snapshot_fields")
    f=study.frozen()
    inputs=sorted(r["input_id"] for r in f["effective"])
    need(x["fixture"]==f["fixture"] and type(x["observations"]) is list and len(x["observations"])==3,"bad_snapshot_fixture")
    prior_tick=0
    for i,(arm,r) in enumerate(zip(study.ARMS,x["observations"])):
        gen=int(i==2)
        need(set(r)=={"arm","tick","generation","powered","output_clear","stocks","rows"} and r["arm"]==arm
             and type(r["tick"]) is int and prior_tick<r["tick"]<2**53 and type(r["generation"]) is int and r["generation"]==gen
             and r["powered"] is True and r["output_clear"] is True and r["stocks"]=={a:1 for a in inputs}
             and all(type(n) is int for n in r["stocks"].values()) and r["rows"]==rows_for(f["effective"][gen],f["fixture"]["target"],inputs)
             and all(type(row["consume"]) is int and type(row["yield"]) is int for row in r["rows"] if row["status"]=="effective_exact"),
             "unmatched_native_triad")
        prior_tick=r["tick"]
    return x


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase",choices=("scope","capture"))
    p.add_argument("--game",type=Path)
    p.add_argument("--launch")
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    s=scope("middle")
    if args.phase=="scope":
        print(study.sha(s))
        return
    need(args.game is not None and args.launch and args.out is not None,"missing_capture_parameters")
    data=encoded(capture(args.game,args.launch,s))
    decode(data,s)
    with os.fdopen(os.open(args.out,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    print("PASS one .267 test world, same current station and companion, real reload, three closed-JVM snapshots and verified save")


if __name__=="__main__":
    try:
        main()
    except Exception:
        raise SystemExit("REJECTED learning snapshot scope, native trace or independent save") from None
