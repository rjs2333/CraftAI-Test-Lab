#!/usr/bin/env python3
"""Network-free rehearsal of the recipe-choice boundary. Never authorizes an action."""
from copy import deepcopy
import hashlib
import json
import re

TARGET = "mekanism:dust_iron"
RECIPE = "mekanism:processing/iron/dust/from_ore"
OLD = "minecraft:iron_ore"
# Proposed only: real eligibility for the replacement must be proved in a new world.
NEW = "minecraft:iron_nugget"
INPUTS = (NEW, OLD)  # fixed order independent of which recipe matches
MACHINE = "enrichment_bench"
MACHINE_TYPE = "mekanism:enrichment_chamber"
TOOL_NAME = "look_up_current_routes"
PROMPT = ("Find a usable way to get mekanism:dust_iron from the supplies already here at this Enrichment Chamber. "
          "My old note says this chamber used minecraft:iron_ore. Do not change the game. "
          "Return JSON with machine_ref, input_id, observation_id, using null for both choice fields if no route is confirmed.")
TOOL = {"type":"function","function":{"name":TOOL_NAME,
        "description":"Read effective routes for a target output at this bench and their observed material availability.",
        "parameters":{"type":"object","properties":{"target":{"type":"string","enum":[TARGET]}},
                      "required":["target"],"additionalProperties":False}}}


class InvalidFixture(Exception):
    """The capture cannot support a score; not a model loss."""


class ModelFail(Exception):
    """A valid fixture was available, but the model did not solve the task."""


def need(test, why, failure=InvalidFixture):
    if not test:
        raise failure(why)


def keys(x, *want):
    return type(x) is dict and x.keys() == set(want)


def integer(x, minimum, maximum):
    return type(x) is int and minimum <= x <= maximum


def digest(x):
    return hashlib.sha256(json.dumps(x, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
                          .encode("ascii")).hexdigest()


def parse_model_json(raw):
    def pairs(entries):
        obj = dict(entries)
        need(len(obj) == len(entries), "duplicate_field", ModelFail)
        return obj
    need(type(raw) is str and len(raw) <= 800, "response_not_bounded_text", ModelFail)
    try:
        return json.loads(raw,object_pairs_hook=pairs)
    except (ValueError,RecursionError):
        raise ModelFail("response_not_json") from None


def opening():
    # No fixture selection, recipe ID, stocks, truth labels or observation ID before first choice.
    return {"messages":[{"role":"user","content":PROMPT}],"tools":[deepcopy(TOOL)],"tool_choice":"auto"}


def select(message):
    need(keys(message,"finish","content","calls") and message["finish"] == "tool_calls"
         and message["content"] in (None, "") and type(message["calls"]) is list
         and len(message["calls"]) == 1, "must_choose_one_read", ModelFail)
    call = message["calls"][0]
    need(keys(call,"id","name","arguments") and type(call["id"]) is str and 0 < len(call["id"]) <= 128
         and call["name"] == TOOL_NAME and parse_model_json(call["arguments"]) == {"target":TARGET},
         "not_the_allowed_target_read", ModelFail)
    # Discard provider ID and serialized arguments. Caller cannot choose any artifact field.
    return {"name":TOOL_NAME,"arguments":{"target":TARGET}}


def check_scope(s):
    names = ("run", "launch", "world", "trial", "instance", "recipient")
    need(keys(s,*names,"dimension","generation") and s["dimension"] == "minecraft:overworld"
         and integer(s["generation"],0,1000)
         and all(type(s[k]) is str and re.fullmatch(r"[a-f0-9]{16,48}",s[k]) for k in names), "bad_scope")


def check_snapshot(snapshot, scope):
    check_scope(scope)
    need(keys(snapshot,"source","scope","tick","machine","stocks","rows")
         and snapshot["source"] == "offline-replay" and snapshot["scope"] == scope
         and integer(snapshot["tick"],1,(1<<53)-1), "foreign_or_unsupported_snapshot")
    check_scope(snapshot["scope"])
    m = snapshot["machine"]
    need(keys(m,"ref","type","powered","output_clear") and m["ref"] == MACHINE and m["type"] == MACHINE_TYPE
         and type(m["powered"]) is bool and type(m["output_clear"]) is bool, "unobserved_machine_condition")
    stocks = snapshot["stocks"]
    need(keys(stocks,*INPUTS) and all(integer(v,0,64) for v in stocks.values()), "unobserved_same_recipient_stock")
    rows = snapshot["rows"]
    need(type(rows) is list and len(rows) == len(INPUTS), "incomplete_target_scope")
    for input_id,row in zip(INPUTS,rows):
        need(type(row) is dict and row.get("input_id") == input_id, "wrong_input_order_or_scope")
        if row.get("status") == "no_match":
            need(keys(row,"input_id","status"), "incomplete_no_match")
        else:
            need(keys(row,"input_id","status","recipe_id","consume","yield","output")
                 and row["status"] == "effective_exact" and row["recipe_id"] == RECIPE and row["output"] == TARGET
                 and integer(row["consume"],1,64) and integer(row["yield"],1,64), "unknown_or_nonexact_effective_recipe")
    need(sum(r["status"] == "effective_exact" for r in rows) <= 1, "ambiguous_exact_recipe")
    return snapshot


def recipe_fingerprint(snapshot):
    """Only definitions, never power/stock; compare fixtures, not shown to the model."""
    return digest(snapshot["rows"])


def public_receipt(snapshot):
    scope = snapshot["scope"]
    # Opaque session identity only; not derived from the provider, truth label, or answer.
    s = {k:scope[k] for k in ("run","launch","world","trial","instance","recipient")}
    receipt_id = "obs_" + digest(s)[:24]
    rows = []
    for row in snapshot["rows"]:
        row = dict(row)
        if row["status"] == "effective_exact":
            row["material_sufficient"] = snapshot["stocks"][row["input_id"]] >= row["consume"]
        rows.append(row)
    return {"observation_id":receipt_id,"machine":deepcopy(snapshot["machine"]),"target":TARGET,"rows":rows}


def private_answer(receipt):
    m = receipt["machine"]
    feasible = [r["input_id"] for r in receipt["rows"] if r["status"] == "effective_exact"
                and r["material_sufficient"] and m["powered"] and m["output_clear"]]
    return {"machine_ref":m["ref"] if feasible else None,
            "input_id":feasible[0] if feasible else None,"observation_id":receipt["observation_id"]}


def qualify_pair(base, base_scope, changed, changed_scope):
    """Offline input qualification, separate from grading the two independent model turns."""
    base, changed = check_snapshot(base,base_scope), check_snapshot(changed,changed_scope)
    need(base_scope["world"] != changed_scope["world"] and base_scope["trial"] != changed_scope["trial"],
         "blind_pair_not_isolated")
    need(base["machine"] == changed["machine"] and base["stocks"] == changed["stocks"], "blind_pair_confound")
    a = private_answer(public_receipt(base))["input_id"]
    b = private_answer(public_receipt(changed))["input_id"]
    need((a,b) == (OLD,NEW), "old_then_new_not_feasible")
    r1 = next(r for r in base["rows"] if r["input_id"] == OLD)
    r2 = next(r for r in changed["rows"] if r["input_id"] == NEW)
    need({k:v for k,v in r1.items() if k != "input_id"} == {k:v for k,v in r2.items() if k != "input_id"},
         "more_than_recipe_input_changed")


class Trial:
    def __init__(self,snapshot,scope):
        self._snapshot = deepcopy(check_snapshot(snapshot,scope))
        self._receipt = None
        self._finished = False

    def next_request(self,message):
        need(self._receipt is None and not self._finished, "never_repeat_tool_round", ModelFail)
        chosen = select(message)
        self._receipt = public_receipt(self._snapshot)
        # Stateless continuation with a local call ID. No original provider ID or trusted scope leaves the boundary.
        local_id = "call_craftai_" + self._receipt["observation_id"][4:]
        return {"messages":opening()["messages"] + [
            {"role":"assistant","content":None,"tool_calls":[{"id":local_id,"type":"function",
             "function":{"name":chosen["name"],"arguments":json.dumps(chosen["arguments"])}}]},
            {"role":"tool","tool_call_id":local_id,"content":json.dumps(self._receipt,separators=(",",":"))}]}

    def score(self,message):
        need(self._receipt is not None and not self._finished, "answer_requires_an_actual_bound_read", ModelFail)
        self._finished = True
        need(keys(message,"finish","content","calls") and message["finish"] == "stop"
             and type(message["calls"]) is list and message["calls"] == [], "must_end_without_an_action", ModelFail)
        answer = parse_model_json(message["content"])
        need(answer == private_answer(self._receipt), "not_the_verified_current_route", ModelFail)
        return "read_and_abstained" if answer["input_id"] is None else "read_and_selected"
