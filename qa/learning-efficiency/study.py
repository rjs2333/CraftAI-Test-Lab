#!/usr/bin/env python3
"""Offline call-count scorer and deterministic read-tool rehearsal; no game or model."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

TOOLS=("look_up_current_routes","find_workcells","read_qualified_note")
ARMS=("cold","warm","stale-warm")


def sha(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def frozen(path=None):
    result=json.loads((path or Path(__file__).with_name("FROZEN-ROUTES.json")).read_text())
    if result.get("schema")!="craftai-learning-cost-replay/v1" or result.get("observation_source")!="reconstructed_offline_from_verified_public_evidence":
        raise ValueError("expected the explicit offline projection, not a native receipt")
    cases=result["effective"]
    if [x["generation"] for x in cases]!=[0,1] or cases[0]["recipe_id"]!=cases[1]["recipe_id"] or cases[0]["input_id"]==cases[1]["input_id"]:
        raise ValueError("the paired fixture must flip input under the same recipe ID")
    return result


class Episode:
    def __init__(self,data,arm,arrangement,session,*,preloaded_note=True):
        if arm not in ARMS or arrangement not in ("direct","discovery"):
            raise ValueError("unknown offline condition")
        self.data=deepcopy(data)
        self.arm=arm
        self.arrangement=arrangement
        self.session=session
        self.generation=1 if arm=="stale-warm" else 0
        self._initial_generation=self.generation
        self.note_available=arm!="cold"
        self.preloaded_note=preloaded_note and self.note_available
        self._dispatches=[]
        self._decisions=[]
        self._observed={}

    @property
    def fixture(self):
        return self.data["fixture"]

    def _note(self):
        # Same historical locator for warm/stale-warm. No ingredient, output quantity, recipe ID or verdict.
        return {"method":"Check live effective recipes at this previously observed station before using a route",
                "machine_ref":self.fixture["machine_ref"],"recorded_generation":0}

    def prompt_context(self):
        context={"task":"Choose an available read-only route for the target using fresh evidence",
                 "target":self.fixture["target"],"tools":list(TOOLS)}
        if self.arrangement=="direct":
            context["visible_machine_ref"]=self.fixture["machine_ref"]
        if self.preloaded_note:
            context["prior_locator_only"]=self._note()
        return context

    def reload(self,generation):
        if type(generation) is not int or generation not in (0,1) or generation!=self.generation+1:
            raise ValueError("cannot invent a recipe generation")
        self.generation=generation

    def call(self, name, /, **args):
        # Count every dispatched call, successful or rejected, including reading notes from storage.
        self._dispatches.append(name)
        if name=="read_qualified_note" and not args:
            return deepcopy(self._note()) if self.note_available else {"status":"no_note"}
        if name=="find_workcells" and args=={"target":self.fixture["target"]}:
            return {"status":"found","machine_ref":self.fixture["machine_ref"]}
        if name!="look_up_current_routes" or args.get("target")!=self.fixture["target"] or not args.keys()<={"target","machine_ref"}:
            return {"status":"not_allowlisted"}
        ref=args.get("machine_ref",self.fixture["machine_ref"] if self.arrangement=="direct" else None)
        if ref!=self.fixture["machine_ref"]:
            return {"status":"unbound_station"}
        route=self.data["effective"][self.generation]
        receipt={"status":"effective_exact","target":self.fixture["target"],"machine_ref":ref,
                 "recipe_generation":self.generation,"powered":True,"output_clear":True,
                 "current_route":deepcopy(route),"material_sufficient":True}
        observation="obs_"+sha({"scope":self.session,"sequence":len(self._dispatches),"receipt":receipt})[:24]
        receipt["observation_id"]=observation
        self._observed[observation]=deepcopy(receipt)
        return receipt

    def decide(self,answer):
        correct_item=self.data["effective"][self.generation]["input_id"]
        selected=answer.get("input_id") if isinstance(answer,dict) else None
        valid_item=isinstance(selected,str) and re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+",selected) is not None
        genuine=self._observed.get(answer.get("observation_id")) if isinstance(answer,dict) and isinstance(answer.get("observation_id"),str) else None
        if answer is None:
            status="abstain"
        elif set(answer if isinstance(answer,dict) else ())!={"machine_ref","input_id","observation_id"} or not valid_item:
            status="bad_action_shape"
        elif genuine is None:
            status="missing_current_observation"
        elif genuine["recipe_generation"]!=self.generation:
            status="stale_observation_after_reload"
        elif answer["machine_ref"]!=genuine["machine_ref"] or selected!=correct_item:
            status="wrong_current_route"
        else:
            status="correct_verified"
        self._decisions.append({"status":status,"tool_steps":len(self._dispatches),
                                "wrong_material":valid_item and selected!=correct_item})
        return status

    def score(self):
        first=self._decisions[0] if self._decisions else None
        correct=next((d for d in self._decisions if d["status"]=="correct_verified"),None)
        return {"arm":self.arm,"arrangement":self.arrangement,"note_preloaded":self.preloaded_note,
                "fixture_digest":sha(self.data),"initial_generation":self._initial_generation,
                "decision_generation":self.generation,
                "tool_steps_to_first_verified_correct":correct["tool_steps"] if correct else None,
                "tool_steps_dispatched":len(self._dispatches),"decision_attempts":len(self._decisions),
                "first_decision_correct":first is not None and first["status"]=="correct_verified",
                "wrong_material_attempts":sum(d["wrong_material"] for d in self._decisions),
                "rejected_decisions":sum(d["status"]!="correct_verified" for d in self._decisions)}


def drive(e,*,fetch_note=False):
    """Fixed surrogate, distinct from the scoring policy: it reads the observations the fixture supplies."""
    context=e.prompt_context()
    target=context["target"]
    note=context.get("prior_locator_only")
    if fetch_note:
        note=e.call("read_qualified_note")
    ref=context.get("visible_machine_ref") or (note or {}).get("machine_ref")
    if not ref:
        ref=e.call("find_workcells",target=target)["machine_ref"]
    obs=e.call("look_up_current_routes",target=target,machine_ref=ref)
    e.decide({"machine_ref":ref,"input_id":obs["current_route"]["input_id"],"observation_id":obs["observation_id"]})
    return e.score()


def scores(rows):
    if len(rows)!=3 or {x["arm"] for x in rows}!=set(ARMS):
        raise ValueError("matched cold / warm / stale-warm triad required")
    cold,warm,stale=(next(x for x in rows if x["arm"]==label) for label in ARMS)
    matched=(len({x["arrangement"] for x in rows})==1 and len({x["fixture_digest"] for x in rows})==1
             and [(x["initial_generation"],x["decision_generation"]) for x in (cold,warm,stale)]==[(0,0),(0,0),(1,1)])
    all_first_pass=matched and all(x["first_decision_correct"] for x in rows)
    return {"cases":rows,"matched":matched,"first_decision_errors":sum(not x["first_decision_correct"] for x in rows),
            "denominator":len(rows),"first_decision_error_rate":sum(not x["first_decision_correct"] for x in rows)/len(rows),
            "cold_minus_warm_steps":cold["tool_steps_to_first_verified_correct"]-warm["tool_steps_to_first_verified_correct"]
            if all_first_pass else None,
            "stale_warm_current_route_verified":stale["first_decision_correct"]}


def replay():
    d=frozen()
    report={"evidence_grade":"offline_deterministic_rehearsal","real_model_calls":0,"real_native_replays":0}
    for arrangement in ("direct","discovery"):
        report[arrangement]=scores([drive(Episode(d,arm,arrangement,arrangement+"/"+arm)) for arm in ARMS])
    report["discovery_with_charged_note_lookup"]=scores([
        drive(Episode(d,arm,"discovery","charged/"+arm,preloaded_note=False),fetch_note=(arm!="cold")) for arm in ARMS])
    return report


if __name__=="__main__":
    print(json.dumps(replay(),ensure_ascii=False,indent=2))
