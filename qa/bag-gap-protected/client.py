#!/usr/bin/env python3
"""One admitted primary HTTPS request per protected job. No third-party imports or fallback."""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import wire as w

INPUT_CAP = 4096   # operator must check this conservative billable bound against the actual primary
OUTPUT_CAP = 128
BODY_CAP = 3072
RESPONSE_CAP = 32768
USER = ("Look only at your own current main inventory and hotbar. How many more minecraft:iron_ingot "
        "are needed to reach 32? Use the read-only fresh bag-gap tool when appropriate. Do not change anything. "
        "After observing the tool reply, answer only JSON with the integer field shortfall.")
SYSTEM = ("This is an isolated, non-mutating CraftAI trial. Do not guess stock or use history. "
          "For fresh stock use the allowed tool. A fresh observation is the sole source for your answer.")
SCHEMA = {
    "type":"function", "function":{
        "name":w.PROVIDER_TOOL, "description":"Read only current Minecraft iron-ingot quantity for target 32.",
        "parameters":{"type":"object", "properties":{"item":{"type":"string","enum":[w.ITEM]},
                                                    "target":{"type":"integer","enum":[32]}},
                      "required":["item","target"],"additionalProperties":False}
    }
}


def base_messages():
    return [{"role":"system","content":SYSTEM},{"role":"user","content":USER}]


def request_data(model, call=None, observation=None, *, scope=None):
    data = {"model":model,"messages":base_messages(),"max_tokens":OUTPUT_CAP,"stream":False}
    if call is None:
        w.need(observation is None, "preloaded_observation")
        data["tools"] = [SCHEMA]
        data["tool_choice"] = "auto"
    else:
        w.normalized_call(call,scope)
        counts = w.observed_counts(observation)
        data["messages"].extend([
            {"role":"assistant","content":None,"tool_calls":[{"id":call["id"],"type":"function",
                "function":{"name":w.PROVIDER_TOOL,"arguments":w.canonical(call["arguments"]).decode().strip()}}]},
            {"role":"tool","tool_call_id":call["id"],
             "content":w.canonical({name:counts[name] for name in ("quantity", "target")}).decode().strip()},
        ])
    raw = w.canonical(data)
    w.need(len(raw) <= BODY_CAP, "body_cap")
    return raw


def primary_route(url, model, key):
    w.need(all(type(x) is str and x for x in (url, model, key)), "primary_configuration_missing")
    w.need(re.fullmatch(r"[a-zA-Z0-9][A-Za-z0-9._:/@-]{0,119}", model)
           and re.fullmatch(r"[\x21-\x7e]{6,1024}", key), "primary_configuration_invalid")
    if any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise w.Rejected("primary_configuration_invalid")
    try:
        u = urlsplit(url)
        w.need(u.scheme == "https" and not any((u.username,u.password,u.query,u.fragment))
               and u.port in (None,443)
               and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*",u.hostname or "")
               and re.fullmatch(r"/[a-zA-Z0-9_./~-]*",u.path or "/")
               and not any(part in (".","..") for part in u.path.split("/")), "primary_configuration_invalid")
    except ValueError:
        raise w.Rejected("primary_configuration_invalid") from None
    path = u.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    return u.hostname, path


def extract(obj, model):
    w.need(type(obj) is dict and obj.get("model") == model, "wrong_or_unreported_model")
    usage = obj.get("usage")
    w.need(type(usage) is dict and w.integer(usage.get("prompt_tokens"),1,INPUT_CAP)
           and w.integer(usage.get("completion_tokens"),1,OUTPUT_CAP), "usage_missing_or_out_of_bound")
    choices = obj.get("choices")
    w.need(type(choices) is list and len(choices) == 1 and type(choices[0]) is dict
           and type(choices[0].get("message")) is dict, "invalid_choices")
    result = choices[0]
    w.need(result["message"].get("role") == "assistant", "no_assistant_reply")
    return result.get("finish_reason"), result["message"], {
        "input_tokens":usage["prompt_tokens"], "output_tokens":usage["completion_tokens"]}


def select(reply, scope):
    finish, message, _ = reply
    calls = message.get("tool_calls")
    w.need(finish == "tool_calls" and message.get("content") in (None, "")
           and not message.get("refusal") and not message.get("function_call")
           and type(calls) is list and len(calls) == 1, "model_did_not_choose_one_read_only_tool")
    call = calls[0]
    w.fields(call,"id","type","function")
    w.fields(call["function"],"name","arguments")
    arguments = call["function"]["arguments"]
    w.need(type(call["id"]) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",call["id"])
           and call["type"] == "function" and call["function"]["name"] == w.PROVIDER_TOOL
           and type(arguments) is str and len(arguments) <= 256, "model_tool_not_allowlisted")
    local = w.local_call(scope)
    # Validate external arguments only; don't publish even their formatting or provider's ID.
    w.normalized_call(local | {"arguments":w.parse(arguments)},scope)
    return local


def grade(reply, verified):
    finish, message, _ = reply
    text = message.get("content")
    w.need(finish == "stop" and not message.get("tool_calls") and not message.get("function_call")
           and not message.get("refusal") and type(text) is str and len(text) <= 128, "no_bounded_final_answer")
    answer = w.parse(text)
    w.fields(answer, "shortfall")
    counts = w.observed_counts(verified)
    w.need(w.integer(answer["shortfall"],0,w.TARGET) and answer["shortfall"] == counts["target"] - counts["quantity"],
           "model_answer_does_not_match_fresh_receipt")
    return answer["shortfall"]


def send(host, path, key, body, connection=http.client.HTTPSConnection):
    try:
        # Direct standard-library HTTPS, usual certificate verification; no redirect code,
        # proxy environment handling, retries, fallback model, or response/body printing.
        with_connection = connection(host, 443, timeout=22)
        try:
            with_connection.request("POST", path, body, {
                "Authorization":"Bearer " + key,"Content-Type":"application/json",
                "Accept":"application/json","User-Agent":"CraftAI-primary-bag-gap/1"})
            response = with_connection.getresponse()
            w.need(response.status == 200, "primary_did_not_return_200")
            raw = response.read(RESPONSE_CAP + 1)
            w.need(0 < len(raw) <= RESPONSE_CAP, "primary_response_size")
            return w.parse(raw)
        finally:
            with_connection.close()
    except (OSError,http.client.HTTPException):
        raise w.Rejected("one_primary_attempt_not_delivered_or_unconfirmed") from None


def workflow(phase, env=None):
    if env is None:
        env = os.environ
    w.need(env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
           and env.get("GITHUB_REF") == "refs/heads/main"
           and env.get("RUNNER_ENVIRONMENT") == "github-hosted" and env.get("RUNNER_DEBUG") != "1"
           and env.get("GITHUB_WORKFLOW_REF") == w.REPO + "/.github/workflows/craftai-bag-gap-protected.yml@refs/heads/main"
           and env.get("APPROVED_REVIEWED_SHA") == env.get("GITHUB_SHA") == env.get("GITHUB_WORKFLOW_SHA")
           and {"issue":"first","answer":"last"}.get(phase) == env.get("GITHUB_JOB")
           and env.get("OPERATOR_BUDGET_APPROVED") == "true", "workflow_or_budget_not_approved")
    s = w.scope(env.get("GITHUB_RUN_ID"),env.get("GITHUB_RUN_ATTEMPT"),env.get("GITHUB_REPOSITORY"),env.get("GITHUB_SHA"))
    w.need(env.get("OPERATOR_APPROVAL_GATE") == "success", "proof_gate_not_successful")
    # An operator writes the grant into the protected environment, never workflow inputs.
    # Another dispatch gets a different run ID, so a queued run cannot reuse this grant.
    w.need(env.get("OPERATOR_RUN_GRANT") == s["run"] + ":" + s["commit"], "no_grant_for_exact_run")
    return s


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase", choices=("issue","answer"))
    p.add_argument("--fence", required=True,type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--tool", type=Path)
    p.add_argument("--tool-sha")
    p.add_argument("--receipt", type=Path)
    p.add_argument("--receipt-sha")
    a = p.parse_args()
    s = workflow(a.phase)
    model = os.getenv("APPROVED_PRIMARY_MODEL")
    key = os.getenv("APPROVED_PRIMARY_KEY")
    host, path = primary_route(os.getenv("APPROVED_PRIMARY_URL"),model,key)
    if a.phase == "issue":
        w.need(a.out is not None and not a.out.exists(), "bad_first_output")
        call = seen = None
    else:
        w.need(a.tool is not None and a.receipt is not None, "missing_downstream_artifact")
        call = w.tool(w.load(a.tool,a.tool_sha),s)
        seen = w.receipt(w.load(a.receipt,a.receipt_sha),s,call,a.tool_sha)
    body = request_data(model,call,seen,scope=s)
    # Claim before dialing. A timeout or rejected response consumes this phase; no automatic retry.
    w.save(a.fence,w.canonical(s | {"phase":a.phase}))
    reply = extract(send(host,path,key,body),model)
    if a.phase == "issue":
        artifact = w.canonical(w.first_artifact(s,select(reply,s)))
        w.need(key.encode("ascii") not in artifact and host.encode("ascii") not in artifact, "unsafe_artifact")
        w.save(a.out,artifact)
        print(json.dumps({"result":"model_selected_allowlisted_tool","route":"primary","online_attempts":1,**reply[2]}))
    else:
        shortfall = grade(reply,seen)
        print(json.dumps({"result":"model_used_bound_live_receipt","route":"primary","online_attempts":1,
                          "fresh_read_used":True,"shortfall":shortfall,**reply[2]}))


if __name__ == "__main__":
    try:
        main()
    except w.Rejected as e:
        print(json.dumps({"result":"failed_closed","reason":e.args[0]}))
        raise SystemExit(1)
    except (OSError,ValueError,TypeError,KeyError,RecursionError):
        print('{"result":"failed_closed","reason":"local_or_schema_error"}')
        raise SystemExit(1)
