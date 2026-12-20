#!/usr/bin/env python3
"""Pure request/decision functions; never obtain credentials or dial an endpoint."""
from copy import deepcopy
import json

import binding as b
from replay import TOOL, TOOL_NAME, select

PROMPT=("Using only materials currently available at this Enrichment Chamber, identify a usable route to "
        "mekanism:dust_iron. Do not change the game. Use a fresh observation. Return only JSON containing "
        "machine_ref, input_id, observation_id (null for the two choice fields if no route is verified).")
MAX_TOKENS=128
BODY_CAP=3072
MAX_PER_PHASE=2


def opening(model):
    return {"model":model,"messages":[{"role":"user","content":PROMPT}],
            "max_tokens":MAX_TOKENS,"stream":False,"tools":[deepcopy(TOOL)],"tool_choice":"auto"}


def continuation(model,sample):
    data=opening(model)
    del data["tools"], data["tool_choice"]
    local=sample["call_id"]
    data["messages"].extend([
        {"role":"assistant","content":None,"tool_calls":[{"id":local,"type":"function",
         "function":{"name":TOOL_NAME,"arguments":json.dumps({"target":b.TARGET})}}]},
        {"role":"tool","tool_call_id":local,"content":b.canonical(b.payload(sample)).decode("ascii").strip()},
    ])
    return data


class Calls:
    def __init__(self,transport):
        self._send=transport
        self.attempted=0

    def send(self,request):
        raw=b.canonical(request)
        b.need(0<len(raw)<=BODY_CAP and self.attempted<MAX_PER_PHASE,"per_phase_budget")
        self.attempted+=1
        return self._send(raw)


def issue(calls,model,s,backend=b.PROTECTED):
    choices=[]
    for _ in b.LANES:
        reply=calls.send(opening(model))
        select(reply)
        choices.append(reply)
    return b.first(s,*choices,backend=backend)


def answer(calls,model,s,first,receipts,backend=b.PROTECTED):
    x=b.check_final(receipts,s,first,backend)
    found=0
    for sample in x["samples"]:
        if b.grade(calls.send(continuation(model,sample)),sample):
            found+=1
    return found
