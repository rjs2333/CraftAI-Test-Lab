#!/usr/bin/env python3
"""Offline pure-Python controls. Injected fake connection never opens a socket."""
import json
import pathlib
import tempfile

import client as c
import wire as w

MODEL="fixture-model"
KEY="fixture-key-is-inert-only"
BASE="https://api.example.com/v1"
S=w.scope("699","1",w.REPO,"1"*40)
CALL=w.local_call(S)
OBS={"status":"observed","quantity":17,"target":32}
NATIVE=OBS|{"shortfall":15}
EXTERNAL="call_provider_TEST_NOT_TRANSFER_9a8c7"


def rejects(f, code=None):
    try:
        f()
    except w.Rejected as failure:
        if code is not None:
            assert failure.args[0] == code
        return
    raise AssertionError("rejection expected")


def reply(finish, message, *, model=MODEL, usage=None):
    return {"model":model,"choices":[{"finish_reason":finish,"message":{"role":"assistant"}|message}],
            "usage": usage or {"prompt_tokens":181,"completion_tokens":14}}


def call_response(arguments=None, *, external=EXTERNAL):
    args = w.canonical(CALL["arguments"]).decode() if arguments is None else arguments
    return {"id":external,"type":"function","function":{"name":w.PROVIDER_TOOL,"arguments":args}}


def selected(*results):
    return c.select(c.extract(reply("tool_calls",{"content":None,"tool_calls":list(results)}),MODEL),S)


class Fake:
    sent=[]
    status=200
    body=None
    did_read=False

    def __init__(self,host,port,timeout):
        assert (host,port,timeout)==("api.example.com",443,22)

    def request(self,method,path,body,headers):
        assert method=="POST" and path=="/v1/chat/completions"
        assert headers["Authorization"]=="Bearer " + KEY
        Fake.sent.append(json.loads(body))

    def getresponse(self):
        return self

    def read(self, n):
        assert n==c.RESPONSE_CAP+1
        Fake.did_read=True
        return Fake.body

    def close(self):
        pass


def verify():
    host,path=c.primary_route(BASE,MODEL,KEY)
    first=c.request_data(MODEL)
    request=json.loads(first)
    assert request["tool_choice"]=="auto" and request["max_tokens"]==c.OUTPUT_CAP
    assert all(m["role"]!="tool" for m in request["messages"])
    assert b'"quantity"' not in first and w.canonical(OBS).strip() not in first
    Fake.body=w.canonical(reply("tool_calls",{"content":None,"tool_calls":[call_response()]}))
    local = c.select(c.extract(c.send(host,path,KEY,first,Fake),MODEL),S)
    assert local == CALL
    first_bytes = w.canonical(w.first_artifact(S,local))
    assert EXTERNAL.encode() not in first_bytes
    assert first_bytes == w.canonical(w.first_artifact(S,selected(call_response(external="call_other_external_123"))))
    assert first_bytes == w.canonical(w.first_artifact(S,selected(call_response('{"target":32, "item":"minecraft:iron_ingot"}'))))
    assert len(Fake.sent)==1
    rejects(lambda:c.select(c.extract(reply("stop",{"content":"I guessed 15"}),MODEL),S),
            "model_did_not_choose_one_read_only_tool")
    rejects(lambda:selected(call_response(),call_response()))
    rejects(lambda:selected(call_response('{"item":"minecraft:stone","target":32}')))
    rejects(lambda:selected(call_response('{"item":"minecraft:iron_ingot","target":32,"code":"anything"}')))
    rejects(lambda:selected(call_response('{"item":"bad","item":"minecraft:iron_ingot","target":32}')))
    print("PASS first model may choose, sees no stock/fixed answer; absent, multiple, duplicate and non-read-only calls reject")

    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        tool=w.first_artifact(S,CALL)
        data=w.canonical(tool)
        tool_path=root/"tool.json"
        w.save(tool_path,data)
        assert w.tool(w.load(tool_path,w.sha(data)),S)==CALL
        rejects(lambda:w.tool(w.load(tool_path,w.sha(data)),S|{"run":"700"}))
        rejects(lambda:w.tool(tool|{"call":CALL|{"id":EXTERNAL}},S))
        rejects(lambda:w.tool(tool|{"call":w.local_call(S|{"run":"700"})},S))
        rejects(lambda:w.load(tool_path,"2"*64))
        private={"result":"pass","neoforge":"21.1.267","game_source":"verified-keyless-native-.267",
                 "call_id":CALL["id"],"tool_sha256":w.sha(data),"workflow_run":S["run"],"observation":NATIVE,
                 "actual_tool_calls":1,"real_model_calls":0,"local_followup_answer":False,
                 "verified_native_save":True,"receipt_sha256":"a"*64}
        artifact=w.pack_game(S,CALL,w.sha(data),private)
        receipt=root/"receipt.json"
        w.save(receipt,w.canonical(artifact))
        seen=w.receipt(w.load(receipt,w.sha(receipt.read_bytes())),S,CALL,w.sha(data))
        assert seen == OBS and b'"shortfall"' not in receipt.read_bytes()
        rejects(lambda:w.pack_game(S,CALL,w.sha(data),private|{"verified_native_save":False}))
        rejects(lambda:w.pack_game(S,CALL,w.sha(data),private|{"local_followup_answer":True}))
        rejects(lambda:w.pack_game(S,CALL,w.sha(data),private|{"game_source":"synthetic-fixture-only"}))
        rejects(lambda:w.pack_game(S,CALL,w.sha(data),private|{"observation":NATIVE|{"shortfall":16}}))
        rejects(lambda:w.receipt(artifact|{"call_id":"call_wrong"},S,CALL,w.sha(data)))
        rejects(lambda:w.receipt(artifact|{"tool_sha256":"2"*64},S,CALL,w.sha(data)))
        rejects(lambda:w.receipt(artifact|{"observation":OBS|{"status":"unknown"}},S,CALL,w.sha(data)))
        rejects(lambda:w.receipt(artifact|{"observation":NATIVE},S,CALL,w.sha(data)))
        assert KEY.encode() not in data+receipt.read_bytes()
        one=root/"once"
        w.save(one,b"test")
        try: w.save(one,b"attempt again")
        except FileExistsError: pass
        else: raise AssertionError("request point replayed")
    print("PASS same workflow/ID/full SHA, actual-saved-only receipt, no local answer or replayed request point")

    second=c.request_data(MODEL,CALL,seen,scope=S)
    second_turn=json.loads(second)
    assert "tools" not in second_turn and "tool_choice" not in second_turn
    assert second_turn["messages"][-2]["tool_calls"][0]["id"] == second_turn["messages"][-1]["tool_call_id"]==CALL["id"]
    assert json.loads(second_turn["messages"][-1]["content"])=={"quantity":17,"target":32}
    assert EXTERNAL.encode() not in second
    control=c.request_data(MODEL,CALL,OBS|{"quantity":23},scope=S)
    assert json.loads(json.loads(control)["messages"][-1]["content"])=={"quantity":23,"target":32}
    rejects(lambda:c.request_data(MODEL,CALL,NATIVE,scope=S))
    Fake.body=w.canonical(reply("stop",{"content":'{"shortfall":15}'}))
    assert c.grade(c.extract(c.send(host,path,KEY,second,Fake),MODEL),seen)==15
    assert len(Fake.sent)==2
    rejects(lambda:c.grade(c.extract(reply("stop",{"content":'{"shortfall":15}'}),MODEL),OBS|{"quantity":23}))
    assert c.grade(c.extract(reply("stop",{"content":'{"shortfall":9}'}),MODEL),OBS|{"quantity":23})==9
    rejects(lambda:c.grade(c.extract(reply("stop",{"content":'{"shortfall":16}'}),MODEL),seen),
            "model_answer_does_not_match_fresh_receipt")
    rejects(lambda:c.grade(c.extract(reply("tool_calls",{"tool_calls":[call_response()]}),MODEL),seen))
    rejects(lambda:c.extract(reply("stop",{"content":"safe"},model="another-model"),MODEL))
    rejects(lambda:c.extract(reply("stop",{"content":"safe"},usage={"prompt_tokens":4097,"completion_tokens":128}),MODEL))
    print("PASS local game call ID only; two varied live-shaped quantities expose no solved answer; wrong answer/model/tokens fail")

    for status in (307,400,429,502):
        Fake.status=status
        Fake.did_read=False
        count=len(Fake.sent)
        rejects(lambda:c.send(host,path,KEY,second if status==400 else first,Fake),"primary_did_not_return_200")
        assert len(Fake.sent)==count+1 and not Fake.did_read
    for bad in ("http://api.example.com/v1","https://user@api.example.com/v1","https://api.example.com/v1?key=x",
                "https://127.0.0.1/v1","https://api.example.com:444/v1","https://api.example.com/../v1"):
        rejects(lambda:c.primary_route(bad,MODEL,KEY))
    rejects(lambda:c.primary_route(None,MODEL,KEY),"primary_configuration_missing")
    print("PASS fake HTTPS instrumentation: redirects/400 stateless-ID refusal/429/502 each stop at single attempt; no real network")

    grant={"GITHUB_ACTIONS":"true", "GITHUB_EVENT_NAME":"workflow_dispatch", "GITHUB_REF":"refs/heads/main",
           "GITHUB_WORKFLOW_REF":w.REPO+"/.github/workflows/craftai-bag-gap-protected.yml@refs/heads/main",
           "GITHUB_REPOSITORY":w.REPO,"APPROVED_REVIEWED_SHA":S["commit"],"GITHUB_SHA":S["commit"],
           "GITHUB_WORKFLOW_SHA":S["commit"],"RUNNER_ENVIRONMENT":"github-hosted","GITHUB_JOB":"first",
           "GITHUB_RUN_ID":S["run"],"GITHUB_RUN_ATTEMPT":"1","OPERATOR_BUDGET_APPROVED":"true",
           "OPERATOR_RUN_GRANT":S["run"]+":"+S["commit"],"OPERATOR_APPROVAL_GATE":"success"}
    assert c.workflow("issue",grant)==S and c.workflow("answer",grant|{"GITHUB_JOB":"last"})==S
    gate=lambda **changes:c.workflow("issue",grant|changes)
    rejects(lambda:gate(OPERATOR_RUN_GRANT=""),"no_grant_for_exact_run")
    rejects(lambda:gate(GITHUB_RUN_ID="700"),"no_grant_for_exact_run")
    rejects(lambda:gate(GITHUB_RUN_ATTEMPT="2"),"wrong_workflow")
    rejects(lambda:gate(GITHUB_SHA="2"*40,GITHUB_WORKFLOW_SHA="2"*40,APPROVED_REVIEWED_SHA="2"*40),"no_grant_for_exact_run")
    rejects(lambda:gate(GITHUB_REPOSITORY="someone-else/CraftAI-Test-Lab"),"wrong_workflow")
    rejects(lambda:gate(GITHUB_JOB="last"),"workflow_or_budget_not_approved")
    rejects(lambda:gate(RUNNER_DEBUG="1"),"workflow_or_budget_not_approved")
    for status in ("", "waiting", "failure", "cancelled", "skipped"):
        rejects(lambda:gate(OPERATOR_APPROVAL_GATE=status),"proof_gate_not_successful")
        rejects(lambda:c.workflow("answer",grant|{"GITHUB_JOB":"last","OPERATOR_APPROVAL_GATE":status}),
                "proof_gate_not_successful")
    rejects(lambda:c.workflow("answer",grant|{"GITHUB_JOB":"last","GITHUB_RUN_ID":"700"}),"no_grant_for_exact_run")
    print("PASS both request stages require a successful proof gate and private exact-ID/SHA grant; re-run rejected")


if __name__=="__main__":
    verify()
