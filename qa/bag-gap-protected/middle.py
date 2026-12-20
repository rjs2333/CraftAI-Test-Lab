#!/usr/bin/env python3
"""Keyless native game ingress/egress. Never import the provider client."""
import argparse
import os
from pathlib import Path

import wire as w


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("role", choices=("validate-call","seal"))
    p.add_argument("--tool", type=Path, required=True)
    p.add_argument("--tool-sha", required=True)
    p.add_argument("--report", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    env = os.environ
    w.need(not any(name in env for name in ("APPROVED_PRIMARY_KEY","APPROVED_PRIMARY_URL","APPROVED_PRIMARY_MODEL",
                                           "OPERATOR_RUN_GRANT","MINEAI_API_KEY","MINEAI_PROTECTED_RUN_GRANT",
                                           "MINEAI_PROTECTED_BASE_URL","MINEAI_PROTECTED_MODEL","MINEAI_ENDPOINTS",
                                           "OPENAI_API_KEY","ANTHROPIC_API_KEY","CRAFTAI_MOCK_PRIMARY_KEY")),
           "game_received_unexpected_provider_env")
    w.need(env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
           and env.get("GITHUB_REF") == "refs/heads/main"
           and env.get("GITHUB_WORKFLOW_REF") == w.REPO + "/.github/workflows/craftai-bag-gap-protected.yml@refs/heads/main"
           and env.get("OPERATOR_APPROVAL_GATE") == "success"
           and env.get("RUNNER_ENVIRONMENT") == "github-hosted" and env.get("GITHUB_JOB") == "middle"
           and env.get("APPROVED_REVIEWED_SHA") == env.get("GITHUB_SHA") == env.get("GITHUB_WORKFLOW_SHA"), "wrong_game_job")
    s = w.scope(env.get("GITHUB_RUN_ID"),env.get("GITHUB_RUN_ATTEMPT"),env.get("GITHUB_REPOSITORY"),env.get("GITHUB_SHA"))
    call = w.tool(w.load(a.tool,a.tool_sha),s)
    if a.role == "validate-call":
        print(call["id"])
        return
    w.need(a.report is not None and a.out is not None, "missing_verified_report")
    payload = w.canonical(w.pack_game(s,call,a.tool_sha,w.parse(w.bounded(a.report))))
    w.need(len(payload) < w.LIMIT, "receipt_size")
    w.save(a.out,payload)
    print(w.sha(payload))


if __name__ == "__main__":
    try:
        main()
    except w.Rejected as e:
        raise SystemExit("REJECTED " + e.args[0]) from None
    except (OSError,ValueError,TypeError,KeyError,RecursionError):
        raise SystemExit("REJECTED local_or_schema_error") from None
