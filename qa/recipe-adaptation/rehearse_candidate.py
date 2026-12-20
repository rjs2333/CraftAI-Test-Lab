#!/usr/bin/env python3
"""No-key candidate driver: first/last are deterministic, middle can be the real .267 client."""
import argparse
import json
import os
from pathlib import Path

import binding as b
import admission as acontext
import model_dialog as p


def fake_open(raw):
    x=json.loads(raw)
    b.need(x==p.opening("deterministic-not-a-model"),"rehearsal_prompt_changed")
    return {"finish":"tool_calls","content":None,
            "calls":[{"id":"not_a_provider_id","name":b.TOOL_NAME,"arguments":json.dumps({"target":b.TARGET})}]}


def fake_choice(raw):
    x=json.loads(raw)
    b.need(len(x["messages"])==3 and "tools" not in x,"rehearsal_bad_continuation")
    # The substitute reads the scoped functional receipt only; it cannot access private cases or solve a model failure.
    receipt=json.loads(x["messages"][-1]["content"])
    feasible=[r["input_id"] for r in receipt["routes"] if r["status"]=="effective_exact" and r["material_sufficient"]
              and receipt["powered"] and receipt["output_clear"]]
    b.need(len(feasible)==1,"rehearsal_missing_route")
    return {"finish":"stop","calls":[],"content":json.dumps({"machine_ref":receipt["machine_ref"],
            "input_id":feasible[0],"observation_id":receipt["observation_id"]})}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",choices=("issue","answer"))
    parser.add_argument("--out",type=Path)
    parser.add_argument("--calls",type=Path)
    parser.add_argument("--calls-sha")
    parser.add_argument("--receipt",type=Path)
    parser.add_argument("--receipt-sha")
    a=parser.parse_args()
    s=acontext.rehearsal(os.environ,{"issue":"first","answer":"last"}[a.phase])
    if a.phase=="issue":
        b.need(a.out is not None,"missing_rehearsal_tool_file")
        print(b.write(a.out,p.issue(p.Calls(fake_open),"deterministic-not-a-model",s,b.REHEARSAL)))
    else:
        b.need(a.calls is not None and a.receipt is not None and a.calls_sha and a.receipt_sha,"missing_rehearsal_pair")
        result=p.answer(p.Calls(fake_choice),"deterministic-not-a-model",s,b.read(a.calls,a.calls_sha),
                        b.read(a.receipt,a.receipt_sha),b.REHEARSAL)
        print(json.dumps({"benchmarks_passed":result,"real_model_requests":0,"model_backend":"deterministic-rehearsal",
                          "live_execution":False}))


if __name__=="__main__":
    try:
        main()
    except (b.InvalidFixture,b.ModelFail,OSError,ValueError,TypeError,KeyError):
        raise SystemExit("REJECTED keyless pair rehearsal") from None
