#!/usr/bin/env python3
"""Bound real primary calls over one closed .267 world's sealed snapshots, no game actions."""
import argparse
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import re
import sys

import native_study as n
import study as s

MAX_ROUNDS=3
MAX_TOTAL=9
TARGET="mekanism:dust_iron"


def schemas():
    props={"target":{"type":"string","enum":[TARGET]}}
    return [{"type":"function","function":{"name":name,"description":meaning,"parameters":{
        "type":"object","properties":fields,"required":required,"additionalProperties":False}}}
        for name,meaning,fields,required in (
            ("look_up_current_routes","Read the effective recipe and availability for this verified station.",
             props|{"machine_ref":{"type":"string"}},["target"]),
            ("find_workcells","Find the observed candidate workstation for a target.",props,["target"]),
            ("read_qualified_note","Read an old locator-only note if there is one.",{},[]))]


class StopProvider(ValueError):
    pass


class PrimaryFailure(Enum):
    CONFIGURATION = "primary_configuration_rejected"
    TRANSIT = "primary_transit_unconfirmed"
    HTTP = "primary_http_rejected"
    SIZE = "primary_response_size_rejected"
    JSON = "primary_json_rejected"
    MODEL = "primary_model_contract_rejected"
    USAGE = "primary_usage_contract_rejected"
    CHOICES = "primary_choices_contract_rejected"
    ROLE = "primary_role_contract_rejected"
    UNKNOWN = "primary_unclassified_rejection"


class DiagnosedStopProvider(StopProvider):
    def __init__(self, category):
        super().__init__(category.value)
        self.category = category


_WIRE_FAILURE = {
    "primary_configuration_missing": PrimaryFailure.CONFIGURATION,
    "primary_configuration_invalid": PrimaryFailure.CONFIGURATION,
    "one_primary_attempt_not_delivered_or_unconfirmed": PrimaryFailure.TRANSIT,
    "primary_did_not_return_200": PrimaryFailure.HTTP,
    "primary_response_size": PrimaryFailure.SIZE,
    "duplicate_field": PrimaryFailure.JSON,
    "invalid_json": PrimaryFailure.JSON,
    "wrong_or_unreported_model": PrimaryFailure.MODEL,
    "usage_missing_or_out_of_bound": PrimaryFailure.USAGE,
    "invalid_choices": PrimaryFailure.CHOICES,
    "no_assistant_reply": PrimaryFailure.ROLE,
}


def _fixed_primary_failure(error):
    args=error.args
    return (_WIRE_FAILURE.get(args[0],PrimaryFailure.UNKNOWN)
            if len(args)==1 and type(args[0]) is str else PrimaryFailure.UNKNOWN)


class Calls:
    def __init__(self,backend,*,max_total=MAX_TOTAL):
        self.backend=backend
        self.total=0
        self.max_total=max_total

    def call(self,req):
        body=n.encoded(req)
        n.need(len(body)<=3072 and self.total<self.max_total,"learning_attempt_cap")
        self.total+=1
        return self.backend(body)


def one_episode(calls,model,episode,*,tool_schema=None,rounds=MAX_ROUNDS,after=None,current_evidence=None):
    # New message list every time; no earlier arm's model output is ever included.
    ctx=episode.prompt_context()
    ctx.pop("tools",None)
    messages=[{"role":"user","content":"Choose a fresh, currently viable route. Read only, never act. "
                "Return JSON only with machine_ref, input_id, observation_id. Context: "+n.encoded(ctx).decode().strip()}]
    allowed=schemas() if tool_schema is None else tool_schema
    tool_names={d["function"]["name"] for d in allowed}
    early_replies=0
    early_empty=0
    recovery_opened=False
    for i in range(rounds):
        req={"model":model,"messages":messages,"max_tokens":128,"stream":False}
        if i<rounds-1:
            # Only a previously rejected premature reply opens the evidence-only recovery phase.
            # Any allowed tool is selectable; normal first attempts still use auto.
            require_tool=current_evidence is not None and recovery_opened and not current_evidence()
            req|={"tools":allowed,"tool_choice":"required" if require_tool else "auto"}
        finish,msg=calls.call(req)
        if msg.get("refusal"):
            episode.decide(None)
            break
        if finish=="stop" and not msg.get("tool_calls") and not msg.get("function_call"):
            content=msg.get("content")
            empty=content is None or (type(content) is str and not content.strip())
            if empty:
                verified=episode.decide(None)
            else:
                try:
                    decision=json.loads(content,object_pairs_hook=n.unique) if type(content) is str and len(content)<=512 else {}
                except (ValueError,TypeError,RecursionError):
                    decision={}
                verified=episode.decide(decision if type(decision) is dict else {})
            if current_evidence is not None and not current_evidence():
                n.need(verified!="correct_verified","answer_without_current_evidence")
                early_replies+=int(not empty)
                early_empty+=int(empty)
                if not recovery_opened and i+2<rounds:
                    recovery_opened=True
                    messages.append({"role":"user","content":"No final answer can be accepted before the current recipe is verified. "
                                     "Use an available read tool to obtain current evidence before submitting an answer."})
                    continue
            break
        requested=msg.get("tool_calls")
        if (i==rounds-1 or finish!="tool_calls" or type(requested) is not list or len(requested)!=1
                or msg.get("content") not in (None,"") or msg.get("function_call")):
            episode.decide({})
            break
        request=requested[0]
        if type(request) is not dict or request.get("type")!="function" or type(request.get("function")) is not dict:
            episode.decide({})
            break
        f=request["function"]
        try:
            name=f["name"]
            args=json.loads(f["arguments"],object_pairs_hook=n.unique) if len(f["arguments"])<=512 else None
        except (ValueError,TypeError,KeyError,RecursionError):
            episode.decide({})
            break
        if type(name) is not str or name not in tool_names or type(args) is not dict:
            episode.decide({})
            break
        observed=episode.call(name,**args)
        clean="call_craftai_"+s.sha({"scope":episode.session,"ordinal":i})[:24]
        messages.extend([{"role":"assistant","content":None,"tool_calls":[{"type":"function","id":clean,
                         "function":{"name":name,"arguments":n.encoded(args).decode().strip()}}]},
                         {"role":"tool","tool_call_id":clean,"content":n.encoded(observed).decode().strip()}])
    outcome=episode.score()
    if current_evidence is not None:
        outcome|={"pre_evidence_answer_rejections":early_replies,"evidence_recovery_opened":recovery_opened,
                  "pre_evidence_empty_rejections":early_empty,
                  "verified_after_first_rejection":outcome["tool_steps_to_first_verified_correct"] is not None
                  and not outcome["first_decision_correct"]}
    if after is not None and outcome["tool_steps_to_first_verified_correct"] is not None:
        after(messages)
    return outcome


def score_triad(calls,model,native):
    # Create exactly two effective definitions from the validated native rows, not from a synthetic answer fixture.
    effective={}
    for captured in native["observations"]:
        gen=captured["generation"]
        row=next(x for x in captured["rows"] if x["status"]=="effective_exact")
        effective[gen]={"generation":gen,**{k:row[k] for k in ("recipe_id","input_id","consume","yield")}}
    facts={"schema":n.VERSION,"observation_source":native["source"],"effective":[effective[0],effective[1]],"fixture":native["fixture"]}
    outcomes=[]
    for captured in native["observations"]:
        arm=captured["arm"]
        # Cookies stay inside the adapter; they bind observation IDs to native world+stamp, not just workflow/arm.
        session=s.sha({"scope":native["scope"],"identity":native["identity_sha256"],"capture":captured})
        outcomes.append(one_episode(calls,model,s.Episode(facts,arm,"direct",session)))
    result=s.scores(outcomes)
    result|={"scope_of_result":"true_model_replay_of_one_closed_native_world","real_primary_attempts":calls.total,
             "concurrent_live_game":False,"model_actions_in_game":0,
             "result":"all_first_choices_verified" if result["first_decision_errors"]==0 else "not_all_first_choices_verified"}
    return result


def transport(*,diagnose=False):
    path=Path(__file__).resolve().parents[1]/"bag-gap-protected"
    sys.path.insert(0,str(path))
    import client
    import wire
    model=os.getenv("APPROVED_PRIMARY_MODEL")
    key=os.getenv("APPROVED_PRIMARY_KEY")
    try:
        host,endpoint=client.primary_route(os.getenv("APPROVED_PRIMARY_URL"),model,key)
    except wire.Rejected as error:
        if diagnose:
            raise DiagnosedStopProvider(_fixed_primary_failure(error)) from None
        raise StopProvider("primary_configuration_unavailable") from None

    def send(body):
        try:
            finish,msg,_=client.extract(client.send(host,endpoint,key,body),model)
        except wire.Rejected as error:
            if diagnose:
                raise DiagnosedStopProvider(_fixed_primary_failure(error)) from None
            raise StopProvider("primary_attempt_failed_or_unconfirmed_no_retry") from None
        return finish,msg

    return model,send


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--snapshots",required=True,type=Path)
    p.add_argument("--sha",required=True)
    p.add_argument("--fence",required=True,type=Path)
    args=p.parse_args()
    calls=None
    try:
        scope=n.scope("model")
        with os.fdopen(os.open(args.snapshots,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
            raw=f.read(6145)
        n.need(re.fullmatch(r"[a-f0-9]{64}",args.sha) and hashlib.sha256(raw).hexdigest()==args.sha,"unbound_snapshot_file")
        triad=n.decode(raw,scope)
        model,send=transport()
        with args.fence.open("xb") as fence:
            fence.write(n.encoded(scope))
            fence.flush()
            os.fsync(fence.fileno())
        calls=Calls(send)
        result=score_triad(calls,model,triad)
        print(json.dumps(result,separators=(",",":")))
        if result["first_decision_errors"]:
            raise SystemExit(1)
    except Exception:
        print(json.dumps({"result":"snapshot_or_primary_failed_closed","actual_attempts":calls.total if calls else 0,
                          "concurrent_live_game":False,"model_actions_in_game":0}))
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
