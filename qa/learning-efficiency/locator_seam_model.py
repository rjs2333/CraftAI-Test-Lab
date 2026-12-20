#!/usr/bin/env python3
"""Optional protected text-mode trial over one verified, already CLOSED game."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re

import locator_protocol as l
import locator_seam_capture as proof
import native_study as n
import protected_study as p
import study as s

MAX_ROUNDS=4
MAX_TOTAL=3*MAX_ROUNDS+1


def view_of(bundle,i):
    obs=bundle["triad"]["observations"][i]
    ids=bundle["identities"]
    row=next(x for x in obs["rows"] if x["status"]=="effective_exact")
    route=l.Route(row["recipe_id"],row["input_id"],row["consume"],row["yield"])
    station=l.Station(ids["station"],ids["placement"],ids["block"],route,obs["stocks"][row["input_id"]],
                      obs["powered"],obs["output_clear"])
    return l.View(ids["world"],ids["dimension"],ids["owner"],ids["companion"],obs["generation"],obs["tick"],
                  bundle["samples"][i]["sample_sha"],row["output"],station)


def evaluate(calls,model,bundle):
    """Receives checked replay snapshots. No read callback, execution precheck or live sampler."""
    n.need(calls.total==0 and calls.max_total==MAX_TOTAL,"locator_attempt_cap")
    result=[]
    book=l.Notebook()
    registered=False
    for i,arm in enumerate(s.ARMS):
        here=view_of(bundle,i)
        session=l.Session(mode=l.Mode.TEXT,capture=l.HostCapture(here,1,bundle["samples"][i]["read_seq"]),
                          notebook=book,session=s.sha({"source":here.source_digest,"arm":arm}))
        messages=[{"role":"user","content":"Find a current viable read-only route for "+here.target+
                 ". Return one line of JSON, no prose. Each object has action. "
                 "discover(target) finds a station; read_current(target,station) checks it; "
                 "recall_current(target) searches saved locators and rechecks. "
                 "choose(station,input_id,observation_id) requires a current verified receipt; abstain() is allowed."}]

        def send():
            finish,msg=calls.call({"model":model,"messages":messages,"max_tokens":128,"stream":False})
            raw=msg.get("content")
            tool_calls=msg.get("tool_calls")
            non_text_tools=tool_calls is not None and (type(tool_calls) is not list or len(tool_calls)!=0)
            return raw,session.receive_text(raw,finish=finish,refused=bool(msg.get("refusal")),
                       has_tool_frame=non_text_tools or msg.get("function_call") is not None)

        for _ in range(MAX_ROUNDS):
            raw,receipt=send()
            if session.closed:
                break
            # A valid, allowlisted JSON action and fixed handler receipt only; never provider message metadata.
            messages.append({"role":"assistant","content":n.encoded(l.read_action(raw)).decode().strip()})
            if receipt["status"]=="verified_decision":
                if i==0 and session.score()["first_decision_correct"]:
                    messages.append({"role":"user","content":"If there is useful location evidence worth retaining, you may "
                                     "submit remember_locator with its verified observation_id; otherwise abstain."})
                    _,recorded=send()
                    registered=recorded["status"]=="locator_saved"
                break
            messages.append({"role":"user","content":"Read-only host result: "+n.encoded(receipt).decode().strip()})
        result.append({"arm":arm}|session.score())
    learned=registered and all(row["first_decision_correct"] for row in result) and all(
            row["verified_source"]=="refreshed_locator" for row in result[1:])
    savings=result[0]["tool_calls_to_verified_decision"]-result[1]["tool_calls_to_verified_decision"] if learned else None
    return {"cases":result,"verified_locator_registered":registered,"real_primary_attempts":calls.total,
            "gross_cold_minus_warm":savings,
            "net_first_revisit":savings-result[0]["registration_tool_calls"] if learned else None,
            "result":"verified_text_locator_reuse" if learned else "text_locator_reuse_not_demonstrated",
            "source_grade":"already_closed_native_world_replay","observer_native_read_denial_captured":True,
            "concurrent_live_game":False,"model_actions_in_game":0,"fallbacks":0}


def failed_closed(error,calls):
    category=(error.category.value if type(error) is p.DiagnosedStopProvider
              and type(error.category) is p.PrimaryFailure else "locator_local_unclassified")
    return {"result":"text_locator_trial_failed_closed","real_primary_attempts":calls.total if calls else 0,
            "diagnostic":category}


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--snapshots",type=Path,required=True)
    cli.add_argument("--sha",required=True)
    cli.add_argument("--fence",type=Path,required=True)
    args=cli.parse_args()
    calls=None
    try:
        scope=proof.scoped("model")
        with os.fdopen(os.open(args.snapshots,os.O_NOFOLLOW|os.O_RDONLY),"rb") as fd:
            raw=fd.read(8193)
        n.need(re.fullmatch(r"[a-f0-9]{64}",args.sha) and hashlib.sha256(raw).hexdigest()==args.sha,"bad_locator_digest")
        bundle=proof.decode(raw,scope)
        model,transport=p.transport(diagnose=True)
        with args.fence.open("xb") as fence:
            fence.write(n.encoded(scope))
            fence.flush()
            os.fsync(fence.fileno())
        calls=p.Calls(transport,max_total=MAX_TOTAL)
        result=evaluate(calls,model,bundle)
        print(json.dumps(result,separators=(",",":")))
        if result["result"]!="verified_text_locator_reuse":
            raise SystemExit(1)
    except Exception as error:
        print(json.dumps(failed_closed(error,calls),separators=(",",":")))
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
