#!/usr/bin/env python3
"""Protected primary only; reuse the reviewed Test-Lab HTTPS client, never the rehearsal."""
import argparse
import json
import os
from pathlib import Path
import sys

import admission as acontext
import binding as b
import model_dialog as dialogue


def admitted(phase, e):
    b.need(e.get("GITHUB_ACTIONS")=="true" and e.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
           and e.get("GITHUB_REF")=="refs/heads/main" and e.get("RUNNER_ENVIRONMENT")=="github-hosted"
           and e.get("RUNNER_DEBUG")!="1"
           and e.get("GITHUB_WORKFLOW_REF")==b.REPO+"/"+acontext.PROTECTED_FILE+"@refs/heads/main"
           and e.get("APPROVED_REVIEWED_SHA")==e.get("GITHUB_SHA")==e.get("GITHUB_WORKFLOW_SHA")
           and e.get("GITHUB_JOB")=={"issue":"first","answer":"last"}.get(phase)
           and e.get("OPERATOR_APPROVAL_GATE")=="success" and e.get("OPERATOR_RECIPE_BUDGET_APPROVED")=="true",
           "protected_recipe_workflow_not_authorized")
    s=b.current_scope(e)
    b.need(e.get("OPERATOR_RECIPE_RUN_GRANT")==s["run"]+":"+s["commit"],"no_exact_recipe_run_grant")
    return s


def primary():
    prior=Path(__file__).resolve().parents[1]/"bag-gap-protected"
    sys.path.insert(0,str(prior))
    import client
    import wire
    key=os.getenv("APPROVED_PRIMARY_KEY")
    model=os.getenv("APPROVED_PRIMARY_MODEL")
    try:
        host,path=client.primary_route(os.getenv("APPROVED_PRIMARY_URL"),model,key)
    except wire.Rejected:
        raise b.InvalidFixture("primary_route_not_configured") from None

    def send(body):
        try:
            finish,msg,_=client.extract(client.send(host,path,key,body),model)
        except wire.Rejected:
            raise b.InvalidFixture("primary_reply_unverified_no_retry") from None
        b.need(not msg.get("refusal") and not msg.get("function_call"),"unsupported_model_reply",b.ModelFail)
        raw=msg.get("tool_calls")
        raw=[] if raw is None else raw
        b.need(type(raw) is list and len(raw)<=1,"not_one_read_only_call",b.ModelFail)
        clean=[]
        for call in raw:
            b.need(b.keys(call,"id","type","function") and call["type"]=="function"
                   and b.keys(call["function"],"name","arguments"),"unexpected_provider_call_shape",b.ModelFail)
            clean.append({"id":call["id"],**call["function"]})
        return {"finish":finish,"content":msg.get("content"),"calls":clean}

    return model,send


def checked_cases(calls,model,s,tool,receipts,checked):
    packet=b.check_final(receipts,s,tool,b.PROTECTED)
    for sample in packet["samples"]:
        if b.grade(calls.send(dialogue.continuation(model,sample)),sample):
            chosen=next(r["input_id"] for r in sample["rows"] if r["status"]=="effective_exact")
            checked.append({"case":"replacement" if sample["recipe_epoch"] else "baseline",
                            "queried_current_recipe":True,"selected_verified_input":chosen})


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase",choices=("issue","answer"))
    p.add_argument("--fence",type=Path,required=True)
    p.add_argument("--out",type=Path)
    p.add_argument("--calls",type=Path)
    p.add_argument("--calls-sha")
    p.add_argument("--receipt",type=Path)
    p.add_argument("--receipt-sha")
    a=p.parse_args()
    checked=[]
    calls=None
    try:
        s=admitted(a.phase,os.environ)
        if a.phase=="issue":
            b.need(a.out is not None and not a.out.exists(),"bad_tool_artifact_output")
        else:
            b.need(a.calls is not None and a.calls_sha and a.receipt is not None and a.receipt_sha,"missing_bound_pair")
            tool=b.check_first(b.read(a.calls,a.calls_sha),s,b.PROTECTED)
            receipt=b.check_final(b.read(a.receipt,a.receipt_sha),s,tool,b.PROTECTED)
        model,transport=primary()
        b.write(a.fence,{"scope":s,"phase":a.phase})
        calls=dialogue.Calls(transport)
        if a.phase=="issue":
            b.write(a.out,dialogue.issue(calls,model,s,b.PROTECTED))
            print(json.dumps({"result":"autonomous_pair_calls","actual_attempts":calls.attempted}))
        else:
            checked_cases(calls,model,s,tool,receipt,checked)
            print(json.dumps({"result":"pair_read_and_selected","cases":checked,
                              "actual_attempts":calls.attempted,"live_execution":False}))
    except (b.InvalidFixture,b.ModelFail,OSError,ImportError,TypeError,ValueError,KeyError,RecursionError) as err:
        print(json.dumps({"result":"model_not_passed" if isinstance(err,b.ModelFail) else "fixture_or_primary_boundary_failed",
                          "stage":a.phase,"actual_attempts":calls.attempted if calls else 0,"verified_cases_so_far":checked,
                          "reason":str(err) if isinstance(err,(b.ModelFail,b.InvalidFixture)) else "local_or_config"}))
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
