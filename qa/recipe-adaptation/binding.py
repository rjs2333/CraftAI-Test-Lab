#!/usr/bin/env python3
"""Bound read-only recipe witness contract. No provider, network, SDK, or credentials."""
import hashlib
import json
import os
import re

from replay import (INPUTS,MACHINE,MACHINE_TYPE,NEW,OLD,RECIPE,TARGET,TOOL_NAME,InvalidFixture,
                    ModelFail,need,integer,keys,select,parse_model_json)

VERSION = "craftai/recipe-live-read/v1"
REPO = "rjs2333/CraftAI-Test-Lab"
LANES = ("a", "b")  # Transport slots; not exposed to the model.
PROTECTED = "protected-primary"
REHEARSAL = "keyless-deterministic-rehearsal"
LIMIT = 6144


def canonical(obj):
    return (json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(",",":")) + "\n").encode("ascii")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def hex_digest(x):
    return type(x) is str and re.fullmatch(r"[a-f0-9]{64}",x) is not None


def scope(repo,sha1,run,attempt):
    need(repo==REPO and type(sha1) is str and re.fullmatch(r"[a-f0-9]{40}",sha1)
         and type(run) is str and re.fullmatch(r"[1-9][0-9]{0,19}",run) and attempt == "1", "bad_platform_scope")
    return {"repo":repo,"commit":sha1,"run":run,"attempt":1}


def current_scope(env=None):
    e = os.environ if env is None else env
    return scope(e.get("GITHUB_REPOSITORY"),e.get("GITHUB_SHA"),e.get("GITHUB_RUN_ID"),e.get("GITHUB_RUN_ATTEMPT"))


def exact_scope(document,s):
    x = document.get("scope")
    need(keys(x,"repo","commit","run","attempt") and type(x["attempt"]) is int and x==s,"foreign_platform_scope")


def local_id(s,lane,backend=PROTECTED):
    need(backend in (PROTECTED,REHEARSAL), "wrong_backend")
    return "call_craftai_" + sha(canonical({"scope":s,"lane":lane,"tool":TOOL_NAME,"backend":backend}))[:24]


def one_call(s,lane,backend):
    return {"id":local_id(s,lane,backend),"name":TOOL_NAME,"arguments":{"target":TARGET}}


def first(s,*provider_replies,backend=PROTECTED):
    need(len(provider_replies)==2,"pair_required",ModelFail)
    for p in provider_replies:
        select(p)  # Validate actual autonomous selection; intentionally discard provider ID and raw args.
    return {"version":VERSION,"kind":"tool-pair","scope":s,"backend":backend,
            "calls":[one_call(s,lane,backend) for lane in LANES]}


def check_first(x,s,backend=PROTECTED):
    need(keys(x,"version","kind","scope","calls","backend") and x["version"]==VERSION and x["kind"]=="tool-pair",
         "bad_first_envelope")
    exact_scope(x,s)
    need(x["backend"]==backend,"wrong_backend")
    need(x["calls"]==[one_call(s,lane,backend) for lane in LANES],"unexpected_or_forged_tool")
    return x


def read(path, expected=None):
    with os.fdopen(os.open(path,os.O_NOFOLLOW|os.O_RDONLY),"rb") as f:
        data=f.read(LIMIT+1)
    need(0<len(data)<=LIMIT and (expected is None or hex_digest(expected) and sha(data)==expected), "artifact_hash_or_size")

    def pairs(entries):
        x=dict(entries)
        need(len(x)==len(entries),"duplicate_artifact_keys")
        return x
    try:
        obj=json.loads(data,object_pairs_hook=pairs)
    except (ValueError,UnicodeError,RecursionError):
        raise InvalidFixture("not_typed_artifact") from None
    need(canonical(obj)==data,"noncanonical_artifact")
    return obj


def write(path,obj):
    data=canonical(obj)
    need(len(data)<=LIMIT,"artifact_hash_or_size")
    with os.fdopen(os.open(path,os.O_NOFOLLOW|os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return sha(data)


def check_sample(x,s,lane,parent,backend=PROTECTED):
    need(keys(x,"call_id","parent_sha256","identity_sha256","native_tick","recipe_epoch","physical","rows",
              "save_sha256","read_only_save","neoforge","backend","source"),"unexpected_native_fields")
    need(x["backend"]==backend and x["source"]=="native-server-read-verified-by-save","wrong_backend")
    need(x["call_id"]==local_id(s,lane,backend) and x["parent_sha256"]==parent and hex_digest(parent)
         and hex_digest(x["identity_sha256"]) and hex_digest(x["save_sha256"])
         and integer(x["native_tick"],1,(1<<53)-1) and integer(x["recipe_epoch"],0,1)
         and x["read_only_save"] is True and x["neoforge"]=="21.1.267","unbound_or_unverified_native_read")
    p=x["physical"]
    need(keys(p,"powered","output_clear","stocks") and p["powered"] is True and p["output_clear"] is True
         and p["stocks"]=={OLD:1, NEW:1} and all(type(n) is int for n in p["stocks"].values()), "unqualified_physical_state")
    rows=x["rows"]
    need(type(rows) is list and len(rows)==2,"incomplete_native_route_view")
    for i,row in zip(INPUTS,rows):
        need(type(row) is dict and row.get("input_id")==i, "unexpected_input")
        if row.get("status")=="no_match":
            need(keys(row,"input_id","status"),"ambiguous_no_match")
        else:
            need(keys(row,"input_id","status","recipe_id","consume","yield","output")
                 and row["status"]=="effective_exact" and row["recipe_id"]==RECIPE and row["output"]==TARGET
                 and integer(row["consume"],1,1) and integer(row["yield"],2,2),"unsupported_native_definition")
    need(sum(row["status"]=="effective_exact" for row in rows)==1,"no_unique_route_in_a_qualified_case")
    return x


def pack(s,first_packet,samples,backend=PROTECTED):
    parent=sha(canonical(check_first(first_packet,s,backend)))
    need(type(samples) is list and len(samples)==2, "native_pair_incomplete")
    a,b=[check_sample(sample,s,lane,parent,backend) for sample,lane in zip(samples,LANES)]
    need(a["identity_sha256"] != b["identity_sha256"] and a["save_sha256"] != b["save_sha256"],"native_world_reused")
    need({a["recipe_epoch"],b["recipe_epoch"]}=={0,1},"actual_reload_transition_unproved")
    # A paired control changes only the effective input. A fixture error is not a model failure.
    need(a["rows"]!=b["rows"] and a["physical"]==b["physical"],"native_pair_did_not_isolate_recipe_change")
    for v in (a,b):
        matched=next(r["input_id"] for r in v["rows"] if r["status"]=="effective_exact")
        need(matched == (OLD if v["recipe_epoch"]==0 else NEW),"native_route_inconsistent_with_its_epoch")
    return {"version":VERSION,"kind":"read-only-native-pair","scope":s,"backend":backend,
            "calls_sha256":parent,"samples":samples}


def check_final(x,s,first_packet,backend=PROTECTED):
    need(keys(x,"version","kind","scope","calls_sha256","samples","backend"),"invalid_final_artifact")
    exact_scope(x,s)
    need(x["backend"]==backend,"wrong_backend")
    need(x==pack(s,first_packet,x["samples"],backend),"unbound_final_artifact")
    return x


def payload(sample):
    # Tick/epoch and scope remain mandatory in the receipt but never identify the world or the answer to the model.
    # The ID commits to the canonical entire checked sample, including rows, physical facts and save hash.
    ident={"domain":VERSION,"machine_ref":MACHINE,"machine_type":MACHINE_TYPE,"target":TARGET,"receipt":sample}
    data={"observation_id":"obs_"+sha(canonical(ident))[:24],"machine_ref":MACHINE,
          "machine_type":MACHINE_TYPE,"target":TARGET,"powered":sample["physical"]["powered"],
          "output_clear":sample["physical"]["output_clear"],"stocks":dict(sample["physical"]["stocks"]),"routes":[]}
    for row in sample["rows"]:
        one=dict(row)
        if one["status"]=="effective_exact":
            one["material_sufficient"]=sample["physical"]["stocks"][one["input_id"]]>=one["consume"]
        data["routes"].append(one)
    return data


def grade(message,sample):
    need(keys(message,"finish","content","calls") and message["finish"]=="stop" and message["calls"]==[],
         "should_not_write_or_call_again",ModelFail)
    observation=payload(sample)
    chosen=next(r["input_id"] for r in observation["routes"] if r["status"]=="effective_exact" and r["material_sufficient"])
    answer=parse_model_json(message["content"])
    need(answer=={"machine_ref":MACHINE,"input_id":chosen,"observation_id":observation["observation_id"]},
         "not_the_verified_native_route",ModelFail)
    return True
