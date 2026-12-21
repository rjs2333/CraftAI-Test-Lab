"""One protected primary text-contract check. No real request unless every run gate admits it."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

REPO = "rjs2333/CraftAI-Test-Lab"
WORKFLOW = REPO + "/.github/workflows/craftai-primary-text-contract.yml@refs/heads/main"
GOAL = "Reply with one short sentence saying you received this message."
PINS = {
    "client.py": "eb991872f1a973f2cf0e93a92d77c0a75db8f7c820c5f2ddeffe06ecbfcbe1e6",
    "wire.py": "4fffc4b95a439a5c5c716399f8496886ba9afbb4a10b975505272b7d98941f45",
}
WIRE_ERRORS = {
    "primary_configuration_missing": "configuration_missing",
    "primary_configuration_invalid": "configuration_invalid",
    "one_primary_attempt_not_delivered_or_unconfirmed": "transport_unconfirmed",
    "primary_did_not_return_200": "http_rejected",
    "primary_response_size": "response_size_rejected",
    "invalid_json": "json_rejected",
    "duplicate_field": "json_rejected",
    "wrong_or_unreported_model": "model_contract_rejected",
    "usage_missing_or_out_of_bound": "usage_unclassified",
    "invalid_choices": "choices_contract_rejected",
    "no_assistant_reply": "assistant_role_rejected",
}


class Stop(Exception):
    pass


def need(ok, reason):
    if not ok:
        raise Stop(reason)


def load_locked_client():
    base = Path(__file__).resolve().parents[1] / "bag-gap-protected"
    for name, digest in PINS.items():
        path = base / name
        need(path.is_file() and not path.is_symlink() and sha256(path.read_bytes()).hexdigest() == digest,
             "locked_source_rejected")
    sys.path.insert(0, str(base))
    import client
    import wire
    need(Path(client.__file__).resolve() == base / "client.py"
         and Path(wire.__file__).resolve() == base / "wire.py"
         and (client.INPUT_CAP, client.OUTPUT_CAP, client.BODY_CAP, client.RESPONSE_CAP) == (4096, 128, 3072, 32768),
         "locked_source_rejected")
    return client, wire


def workflow(env):
    sha, run = env.get("GITHUB_SHA", ""), env.get("GITHUB_RUN_ID", "")
    flags = {
        "GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": REPO, "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main", "GITHUB_WORKFLOW_REF": WORKFLOW, "GITHUB_JOB": "contract",
        "GITHUB_RUN_ATTEMPT": "1", "RUNNER_ENVIRONMENT": "github-hosted",
        "OPERATOR_APPROVAL_GATE": "success", "OPERATOR_CONTRACT_BUDGET_APPROVED": "true",
    }
    need(all(env.get(k) == v for k, v in flags.items()) and env.get("RUNNER_DEBUG") != "1"
         and re.fullmatch("[a-f0-9]{40}", sha) and sha == env.get("GITHUB_WORKFLOW_SHA") == env.get("APPROVED_REVIEWED_SHA")
         and re.fullmatch("[1-9][0-9]{0,19}", run), "workflow_or_budget_not_approved")
    need(env.get("OPERATOR_CONTRACT_RUN_GRANT") == run + ":" + sha, "exact_run_grant_missing_or_wrong")
    return run, sha


def usage_reason(obj, client):
    # Same first-match order as the historical contract: model, prompt usage, completion usage, then choices.
    # The caller runs this only after the real historical extractor rejected specifically for usage.
    if "usage" not in obj or obj["usage"] is None:
        return "usage_missing"
    usage = obj["usage"]
    if type(usage) is not dict:
        return "usage_shape_invalid"
    for key, reason, maximum in (("prompt_tokens", "prompt_tokens", client.INPUT_CAP),
                                  ("completion_tokens", "completion_tokens", client.OUTPUT_CAP)):
        if key not in usage or usage[key] is None:
            return reason + "_missing"
        value = usage[key]
        if type(value) is not int:
            return reason + "_non_integer"
        if value < 1:
            return reason + "_below_bound"
        if value > maximum:
            return reason + "_above_bound"
    return "usage_unclassified"


USAGE_REASONS = {"usage_missing", "usage_shape_invalid", "usage_unclassified"} | {
    field + "_" + problem for field in ("prompt_tokens", "completion_tokens")
    for problem in ("missing", "non_integer", "below_bound", "above_bound")
}
REASONS = USAGE_REASONS | set(WIRE_ERRORS.values()) | {
    "workflow_or_budget_not_approved", "exact_run_grant_missing_or_wrong", "locked_source_rejected",
    "request_size_rejected", "attempt_already_claimed", "local_or_schema_error",
    "bounded_text_contract_rejected", "primary_contract_pass",
}


def examine(client, wire, obj, model):
    try:
        finish, message, _ = client.extract(obj, model)
    except wire.Rejected as exc:
        if exc.args == ("usage_missing_or_out_of_bound",):
            raise Stop(usage_reason(obj, client)) from None
        raise Stop(WIRE_ERRORS.get(exc.args[0], "local_or_schema_error")) from None
    content = message.get("content")
    need(finish == "stop" and type(content) is str and 0 < len(content.strip()) <= 512
         and all(not message.get(field) for field in ("tool_calls", "function_call", "refusal")),
         "bounded_text_contract_rejected")


def run(env, fence, connect=None):
    attempts = 0
    try:
        run_id, sha = workflow(env)
        client, wire = load_locked_client()
        model = env.get("APPROVED_PRIMARY_MODEL")
        key = env.get("APPROVED_PRIMARY_KEY")
        try:
            host, path = client.primary_route(env.get("APPROVED_PRIMARY_URL"), model, key)
        except wire.Rejected as exc:
            raise Stop(WIRE_ERRORS.get(exc.args[0], "local_or_schema_error")) from None
        body = wire.canonical({"model": model, "messages": [{"role": "user", "content": GOAL}],
                               "max_tokens": client.OUTPUT_CAP, "stream": False})
        need(len(body) <= client.BODY_CAP, "request_size_rejected")
        try:
            wire.save(fence, wire.canonical({"run": run_id, "commit": sha}))
        except FileExistsError:
            raise Stop("attempt_already_claimed") from None
        attempts = 1
        try:
            obj = client.send(host, path, key, body, **({"connection": connect} if connect else {}))
        except wire.Rejected as exc:
            raise Stop(WIRE_ERRORS.get(exc.args[0], "local_or_schema_error")) from None
        examine(client, wire, obj, model)
        return {"status": "pass", "reason": "primary_contract_pass", "attempts_started": attempts}
    except Exception as exc:
        reason = exc.args[0] if type(exc) is Stop and len(exc.args) == 1 and type(exc.args[0]) is str else ""
        return {"status": "rejected", "reason": reason if reason in REASONS else "local_or_schema_error",
                "attempts_started": attempts}


def main():
    # No argparse echoing runtime arguments in a public log.
    result = (run(os.environ, Path(sys.argv[1]))
              if len(sys.argv) == 2 else {"status": "rejected", "reason": "local_or_schema_error", "attempts_started": 0})
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
