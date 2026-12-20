#!/usr/bin/env python3
"""Measure a model choosing to save and later to find an evidence-only note.

The current route always comes from the arm's sealed native snapshot (closed JVM).
The notebook only carries a scoped locator, never a route decision or permission.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import stat

import native_study as n
import protected_study as p
import study as s

MAX_ROUNDS=4
MAX_TOTAL=3*MAX_ROUNDS+1  # one optional enrollment turn, no retry
RECALL="find_saved_route"
SAVE="remember_verified_route"
VERSION="craftai-route-note/v1"


def schema(name,meaning,props):
    return {"type":"function","function":{"name":name,"description":meaning,"parameters":{
        "type":"object","properties":props,"required":list(props),"additionalProperties":False}}}


def run_tools(target):
    key={"target":{"type":"string","enum":[target]}}
    return [
        schema("find_workcells","Find a workstation for the requested product.",key),
        schema("look_up_current_routes","Check the effective recipe and availability at a discovered workstation.",
               key|{"machine_ref":{"type":"string"}}),
        schema(RECALL,"Search saved notes for this product and recheck any matching workstation now.",key),
    ]


def observed_facts(native):
    effective={}
    for captured in native["observations"]:
        gen=captured["generation"]
        row=next(x for x in captured["rows"] if x["status"]=="effective_exact")
        effective[gen]={k:row[k] for k in ("recipe_id","input_id","consume","yield")}|{"generation":gen}
    # A run-local alias for the one actual workstation, resolved by either directory or evidence-only note.
    # The initial model sees no coordinates and no alias to guess. Both paths resolve the same native station.
    scope=s.sha({"parent":native["scope"],"world":native["identity_sha256"],"original":native["fixture"]})
    fixture=native["fixture"]|{"machine_ref":"workcell_"+scope[:14]}
    return {"schema":n.VERSION,"observation_source":native["source"],
            "effective":[effective[0],effective[1]],"fixture":fixture},scope


class Notebook:
    """A singleton disk record held in this fixture, not a production or between-run notebook."""
    def __init__(self,path,scope,target,station,capture):
        self.path=path
        self.entry={"schema":VERSION,"scope":scope,"target":target,"machine_ref":station,
                    "recorded_epoch":capture["generation"],"source_receipt_sha256":s.sha(capture)}

    def save(self):
        try:
            fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        except FileExistsError:
            return False
        with os.fdopen(fd,"wb") as f:
            f.write(n.encoded(self.entry))
            f.flush()
            os.fsync(f.fileno())
        return self.read()==self.entry

    def read(self):
        fd=None
        try:
            fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as f:
                fd=None
                info=os.fstat(f.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
                    return None
                raw=f.read(1025)
            if raw==n.encoded(self.entry):  # exact canonical shape and commitment to this triad's baseline
                return deepcopy(self.entry)
        except OSError:
            return None
        finally:
            if fd is not None:
                os.close(fd)
        return None


class Episode(s.Episode):
    def __init__(self,facts,arm,session,notebook,capture):
        super().__init__(facts,arm,"discovery",session,preloaded_note=False)
        self.notebook=notebook
        self.capture=capture
        self.note_queries=0
        self.native_reads=0
        self._recalled=set()
        self._accepted=None

    def prompt_context(self):
        return {"target":self.fixture["target"]}

    def _current(self,target,ref):
        obs=s.Episode.call(self,"look_up_current_routes",target=target,machine_ref=ref)
        if obs.get("status")=="effective_exact":
            # Existing s.Episode tags the receipt with this arm's current generation and per-arm session.
            # Recheck actual context again from the selected native capture, not from anything in the note.
            rows=[r for r in self.capture["rows"] if r["status"]=="effective_exact"]
            actual=next(iter(rows),{})
            current=obs["current_route"]
            n.need(len(rows)==1 and self.capture["generation"]==self.generation
                   and self.capture["powered"] is True and self.capture["output_clear"] is True
                   and all(actual.get(k)==current[k] for k in ("input_id","recipe_id","consume","yield"))
                   and self.capture["stocks"].get(current["input_id"],0)>=current["consume"],
                   "not_current_viable_native_read")
            self.native_reads+=1
        return obs

    def call(self,name,/,**args):
        if name=="look_up_current_routes" and set(args)=={"target","machine_ref"}:
            return self._current(args["target"],args["machine_ref"])
        if name!=RECALL:
            return super().call(name,**args)
        self.note_queries+=1
        if args!={"target":self.fixture["target"]}:
            self._dispatches.append(name)
            return {"status":"not_allowlisted"}
        entry=self.notebook.read()
        if entry is None:
            self._dispatches.append(name)
            return {"status":"no_qualified_note"}
        baseline=entry["recorded_epoch"]
        n.need(baseline<=self.capture["generation"],"future_notebook_epoch")
        receipt=self._current(args["target"],entry["machine_ref"])
        self._dispatches[-1]=name  # one public invocation; count internal native reads separately
        if receipt.get("status")=="effective_exact":
            self._recalled.add(receipt["observation_id"])
            receipt["notebook_match"]="locator_refreshed_after_reload" if baseline!=self.generation else "locator_refreshed"
        return receipt

    def decide(self,answer):
        status=super().decide(answer)
        if status=="correct_verified":
            self._accepted=answer["observation_id"]
        return status

    def has_current_evidence(self):
        return self.native_reads>0 and any(x["recipe_generation"]==self.generation for x in self._observed.values())

    def remember(self,args):
        return (self.arm=="cold" and self.generation==0 and self._accepted is not None
                and args=={"observation_id":self._accepted} and self.notebook.save())

    def score(self):
        out=super().score()
        return out|{"notebook_queries":self.note_queries,"current_route_reads":self.native_reads,
                    "first_answer_used_refreshed_note":out["first_decision_correct"] and self._accepted in self._recalled,
                    "first_answer_used_note_after_reload":out["first_decision_correct"] and self._accepted in self._recalled
                    and self.generation!=self.notebook.entry["recorded_epoch"],
                    "verified_answer_used_refreshed_note":self._accepted in self._recalled,
                    "verified_answer_used_note_after_reload":self._accepted in self._recalled
                    and self.generation!=self.notebook.entry["recorded_epoch"]}


def enroll(calls,model,messages,episode):
    # Only offered after cold's actually verified answer; never appears in later episodes' prompts.
    # An autonomous tool selection is required; there is no backend autosave or model-authored payload.
    req={"model":model,"messages":messages+[{"role":"user","content":
         "If there is useful verified route evidence worth retaining for a future task, you may retain it. "
         "Otherwise reply without a tool."}],"max_tokens":128,"stream":False,"tool_choice":"auto",
         "tools":[schema(SAVE,"Save the locator from the verified current route receipt, not its output or item quantities.",
                         {"observation_id":{"type":"string"}})]}
    finish,msg=calls.call(req)
    asked=msg.get("tool_calls")
    if (finish!="tool_calls" or type(asked) is not list or len(asked)!=1 or msg.get("refusal")
            or msg.get("function_call") or msg.get("content") not in (None,"")):
        return {"attempted":False,"saved":False}
    item=asked[0]
    f=item.get("function") if type(item) is dict and item.get("type")=="function" else None
    try:
        args=json.loads(f["arguments"],object_pairs_hook=n.unique) if type(f) is dict and len(f["arguments"])<=256 else None
    except (KeyError,TypeError,ValueError,RecursionError):
        args=None
    if type(f) is not dict or f.get("name")!=SAVE:
        return {"attempted":False,"saved":False}
    return {"attempted":True,"saved":episode.remember(args) is True}


def evaluate(calls,model,native,note_path):
    """Entrypoint: the caller must first run canonical native_study.decode on the scoped artifact."""
    n.need(calls.total==0 and calls.max_total==MAX_TOTAL,"dedicated_bounded_model_session_needed")
    n.need(not os.path.lexists(note_path),"fixture_notebook_must_start_empty")
    facts,scope=observed_facts(native)
    target=facts["fixture"]["target"]
    results=[]
    training={"attempted":False,"saved":False,"after_correction":False}

    def after(messages):
        training.update(enroll(calls,model,messages,episode))
        training["after_correction"]=not episode.score()["first_decision_correct"]

    for capture in native["observations"]:
        # New episode and disk handle, no earlier messages/no content loaded into its prompt.
        book=Notebook(note_path,scope,target,facts["fixture"]["machine_ref"],native["observations"][0])
        episode=Episode(facts,capture["arm"],s.sha({"study":scope,"current_capture":capture}),book,capture)
        results.append(p.one_episode(calls,model,episode,tool_schema=run_tools(target),
                                     rounds=MAX_ROUNDS,after=after if capture["arm"]=="cold" else None,
                                     current_evidence=episode.has_current_evidence))
    result=s.scores(results)
    found=training["saved"] and all(x["first_answer_used_refreshed_note"] for x in results[1:])
    eventually_found=training["saved"] and all(x["verified_answer_used_refreshed_note"] for x in results[1:])
    measured=result.pop("cold_minus_warm_steps")
    savings=measured if found else None
    result|={"concurrent_live_game":False,"model_actions_in_game":0,"model_backend_attempts":calls.total,
             "model_requested_save":training["attempted"],"verified_note_saved":training["saved"],
             "enrollment_offered_after_cold_correction":training["after_correction"],
             "note_write_calls":int(training["attempted"]),"both_fresh_episodes_used_refreshed_note":found,
             "both_fresh_episodes_eventually_used_refreshed_note":eventually_found,
             "verified_after_first_rejection":sum(x["verified_after_first_rejection"] for x in results),
             "cold_minus_warm_tool_calls":savings,
             "first_two_same_epoch_jobs_net_saved_tool_calls":(savings-int(training["attempted"])) if savings is not None else None}
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshots",required=True,type=Path)
    parser.add_argument("--sha",required=True)
    parser.add_argument("--fence",required=True,type=Path)
    parser.add_argument("--notebook",required=True,type=Path)
    args=parser.parse_args()
    calls=None
    try:
        scope=n.scope("model")
        n.need(scope.get("profile")=="notebook","dedicated_notebook_workflow_required")
        with os.fdopen(os.open(args.snapshots,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
            raw=f.read(6145)
        n.need(re.fullmatch(r"[a-f0-9]{64}",args.sha) and hashlib.sha256(raw).hexdigest()==args.sha,"unbound_snapshot")
        verified=n.decode(raw,scope)
        n.need(args.notebook.parent==args.fence.parent and not os.path.lexists(args.notebook),"notebook_not_empty")
        model,send=p.transport()
        with args.fence.open("xb") as f:
            f.write(n.encoded(scope))
            f.flush()
            os.fsync(f.fileno())
        calls=p.Calls(send,max_total=MAX_TOTAL)
        result=evaluate(calls,model,verified,args.notebook)
        result|={"scope_of_result":"true_model_replay_of_one_closed_native_world_with_fixture_notebook",
                 "real_primary_attempts":result.pop("model_backend_attempts"),
                 "result":"first_answers_use_verified_notebook" if result["both_fresh_episodes_used_refreshed_note"]
                 and result["first_decision_errors"]==0 else "verified_notebook_after_correction_only"
                 if result["both_fresh_episodes_eventually_used_refreshed_note"] else "notebook_or_first_answer_not_demonstrated"}
        print(json.dumps(result,separators=(",",":")))
        if result["result"]!="first_answers_use_verified_notebook":
            raise SystemExit(1)
    except Exception:
        print(json.dumps({"result":"notebook_or_primary_failed_closed",
                          "primary_attempts":calls.total if calls else 0,"model_actions_in_game":0}))
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
