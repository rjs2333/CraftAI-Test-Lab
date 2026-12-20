#!/usr/bin/env python3
"""Whitelist native locator evidence from one CLOSED integrated server; no HostSampler."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import uuid

import native_study as n
import study as s

SRC="closed_native_locator_snapshot/v1"
GRANT="observer_scoped_read_only"
FIELDS={"world","owner","companion","placement","dimension","block","station"}


def scoped(job):
    scope=n.scope(job)
    n.need(scope.get("profile")=="locator-seam","wrong_locator_workflow")
    return scope


def redact(raw,launch,scope):
    plan=["launch","route_read","recipe","learn_capture","learn_capture","learn_capture","locator_read_denied","learning_saved"]
    n.need([x["type"] for x in raw]==plan,"wrong_locator_sequence")
    origin=raw[3]["receipt"]["stamp"]["scope"]
    denied=raw[6]["receipt"]
    stamp=denied["stamp"]
    saved=raw[7]["receipt"]
    last=raw[5]["receipt"]["stamp"]
    n.need(saved["stamp"]==stamp and stamp["scope"]==origin==last["scope"]
           and type(stamp["recipeEpoch"]) is int and stamp["recipeEpoch"]==1
           and type(stamp["tick"]) is int and stamp["tick"]>last["tick"],"bad_save_after_native_denial")
    # The stable triad parser predates the explicit denial tick. Bind the later save above and
    # pass its last successful read stamp into the legacy shape only, retaining denial separately.
    triad,name,body=n.redact(raw[:6]+[raw[7]|{"receipt":saved|{"stamp":last}}],launch,scope)
    owner=raw[3]["receipt"]["locator"]["owner"]
    n.need(str(uuid.UUID(owner))==owner and uuid.UUID(owner)!=body,"unbound_owner")
    for i,event in enumerate(raw[3:6],1):
        meta=event["receipt"]["locator"]
        n.need(meta=={"owner":owner,"read_seq":i,"grant_epoch":1,"grant_scope":GRANT,"source":"integrated_server_current"}
               and type(meta["grant_epoch"]) is type(meta["read_seq"]) is int,"replayed_or_incomplete_native_read")
    n.need(denied=={"stamp":stamp,"last_read_seq":3,"grant_epoch":2,"scope":GRANT,"lookup_executed":False}
           and type(denied["last_read_seq"]) is type(denied["grant_epoch"]) is int
           and stamp["tick"]>triad["observations"][-1]["tick"],
           "revoked_observer_read_not_proved")
    pseudonym=lambda label,value:s.sha({"run":scope,"private_world_nonce":origin["world"],"domain":label,"value":value})
    identities={"world":pseudonym("world",origin["world"]),"owner":pseudonym("owner",owner),
                "companion":pseudonym("companion",str(body)),"placement":pseudonym("placement",origin["instance"]),
                "dimension":origin["dimension"],"block":origin["block"],
                "station":"cell_"+pseudonym("station",{"world":origin["world"],"pos":origin["at"]})[:16]}
    # Public commitments bind their distinct tick, sequence, role-labelled identities and observed facts.
    samples=[{"read_seq":i,"grant_epoch":1,"sample_sha":s.sha({"scope":scope,"identities":identities,
              "read_seq":i,"obs":obs})} for i,obs in enumerate(triad["observations"],1)]
    proof={"source":SRC,"triad":triad,"identities":identities,"samples":samples,
           "revocation":{"tick":stamp["tick"],"grant_epoch":2,"last_read_seq":3,"scope":GRANT,"lookup_executed":False}}
    return proof,name,body


def decode(raw,scope):
    n.need(scope.get("profile")=="locator-seam" and 0<len(raw)<=8192,"wrong_locator_artifact_domain")
    proof=json.loads(raw,object_pairs_hook=n.unique)
    n.need(n.encoded(proof)==raw and set(proof)=={"source","triad","identities","samples","revocation"}
           and proof["source"]==SRC,"bad_locator_artifact_shape")
    triad=n.decode(n.encoded(proof["triad"]),scope)
    ids=proof["identities"]
    n.need(set(ids)==FIELDS and all(type(ids[k]) is str and re.fullmatch(r"[a-f0-9]{64}",ids[k])
           for k in ("owner","companion","placement","world"))
           and len({ids[k] for k in ("owner","companion","placement","world")})==4
           and ids["dimension"]=="minecraft:overworld" and ids["block"]==triad["fixture"]["machine_type"]
           and re.fullmatch(r"cell_[a-f0-9]{16}",ids["station"]),"bad_locator_identity")
    expected=[{"read_seq":i,"grant_epoch":1,"sample_sha":s.sha({"scope":scope,"identities":ids,
              "read_seq":i,"obs":obs})} for i,obs in enumerate(triad["observations"],1)]
    got=proof["samples"]
    n.need(got==expected and all(type(x["read_seq"]) is type(x["grant_epoch"]) is int for x in got),
           "bad_locator_sample_commitment")
    v=proof["revocation"]
    n.need(v=={"tick":v["tick"],"grant_epoch":2,"last_read_seq":3,"scope":GRANT,"lookup_executed":False}
           and type(v["tick"]) is type(v["grant_epoch"]) is type(v["last_read_seq"]) is int
           and triad["observations"][-1]["tick"]<v["tick"]<2**53,"bad_locator_revocation")
    return proof


def collect(game,launch,scope):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mekanism"))
    from verify_save import nbt,saved_counts
    raw=game/"craftai-live.jsonl"
    n.need(raw.is_file() and not raw.is_symlink() and 0<raw.stat().st_size<32000,"unavailable_native_trace")
    proof,name,body=redact([json.loads(line,object_pairs_hook=n.unique) for line in raw.read_text().splitlines()],launch,scope)
    world=game/"saves"/name
    n.need([p.name for p in world.parent.iterdir()]==[name],"not_exactly_one_test_world")
    n.need(nbt(world/"level.dat")["Data"]["WorldGenSettings"]["dimensions"]["minecraft:overworld"]["generator"]["type"]
           =="minecraft:flat","not_verified_superflat")
    for item,want in {"minecraft:iron_ore":1,"minecraft:iron_nugget":1,"mekanism:dust_iron":0}.items():
        n.need(saved_counts(world,body,item)==want,"independent_native_save_mismatch")
    proof["triad"]["verified_native_save"]=True
    return proof


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("phase",choices=("scope","capture"))
    cli.add_argument("--game",type=Path)
    cli.add_argument("--launch")
    cli.add_argument("--out",type=Path)
    args=cli.parse_args()
    scope=scoped("middle")
    if args.phase=="scope":
        print(s.sha(scope))
        return
    payload=n.encoded(collect(args.game,args.launch,scope))
    decode(payload,scope)
    with os.fdopen(os.open(args.out,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    print("PASS three native reads, scoped Observer denial, same flat-world save; no live route or model run")


if __name__=="__main__":
    try:
        main()
    except Exception:
        raise SystemExit("REJECTED locator native scope, reads, grant or save") from None
