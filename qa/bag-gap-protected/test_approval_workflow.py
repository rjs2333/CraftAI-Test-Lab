#!/usr/bin/env python3
"""Local structural check and fail-closed DAG rehearsal: no GitHub API or secret store."""
import re
from pathlib import Path

import yaml


def verify():
    source = Path(__file__).with_name("craftai-bag-gap-protected.review.yml").read_text()
    wf = yaml.load(source, Loader=yaml.BaseLoader)
    assert list(wf["on"]) == ["workflow_dispatch"]
    assert set(wf["on"]["workflow_dispatch"]["inputs"]) == {"reviewed_commit", "budget_approved"}
    assert wf["permissions"] == {"contents":"read"}
    jobs = wf["jobs"]
    assert set(jobs) == {"gate", "first", "middle", "last"}
    assert "vars." not in source

    gate = jobs["gate"]
    assert gate["environment"] == "mineai-proof-approval" and gate["permissions"] == {}
    assert set(gate) == {"name", "if", "runs-on", "timeout-minutes", "permissions", "environment", "steps"}
    assert gate["steps"] == [{"name":"Mark the platform approval gate complete",
                              "run":r"printf '%s\n' 'Proof approval gate complete; no provider request.'"}]
    assert gate["if"] == ("github.repository == 'rjs2333/CraftAI-Test-Lab' && github.ref == 'refs/heads/main' && "
                          "github.run_attempt == 1 && inputs.budget_approved && inputs.reviewed_commit == github.sha")
    assert [n for n,j in jobs.items() if j.get("environment")=="mineai-test"] == ["first", "last"]
    assert "environment" not in jobs["middle"]

    expected_needs = {"first":["gate"], "middle":["gate", "first"], "last":["gate", "first", "middle"]}
    should_use_secrets = {"MINEAI_PROTECTED_BASE_URL","MINEAI_PROTECTED_MODEL","MINEAI_API_KEY","MINEAI_PROTECTED_RUN_GRANT"}
    for name, needed in expected_needs.items():
        job = jobs[name]
        assert (job["needs"] if type(job["needs"]) is list else [job["needs"]]) == needed
        assert job["if"] == "success() && needs.gate.result == 'success' && github.run_attempt == 1"
        cred_steps = [step for step in job["steps"] if "secrets." in str(step)]
        gate_steps = [step for step in job["steps"] if "OPERATOR_APPROVAL_GATE" in step.get("env",{})]
        assert len(gate_steps)==1 and gate_steps[0]["env"]["OPERATOR_APPROVAL_GATE"] == "${{ needs.gate.result }}"
        if name == "middle":
            assert not cred_steps and "env -i PATH" in Path(__file__).with_name("middle-ci.sh").read_text()
        else:
            assert cred_steps == gate_steps
            assert set(re.findall(r"secrets\.([A-Z_]+)",str(cred_steps[0]))) == should_use_secrets
        for step in job["steps"]:
            if "checkout@" in step.get("uses", ""):
                assert step["with"]["persist-credentials"] == "false"
    print("PASS reviewed YAML: empty least-privilege gate; unchanged shared environment mapping; keyless game")

    def eligible(name, statuses, attempt=1):
        job = jobs[name]
        assert job["if"].startswith("success() && ")  # fail-closed simulation of the exact predicate checked above
        needed = job["needs"] if type(job["needs"]) is list else [job["needs"]]
        return attempt==1 and all(statuses.get(req) == "success" for req in needed)

    good = {"gate":"success", "first":"success", "middle":"success"}
    for name in expected_needs:
        for not_approved in (None, "waiting", "failure", "cancelled", "skipped"):
            assert not eligible(name, good|{"gate":not_approved})
        assert not eligible(name,good,attempt=2)
        assert eligible(name,good)
    assert not eligible("middle",good|{"first":"failure"})
    assert not eligible("last",good|{"first":"failure"})
    assert not eligible("last",good|{"middle":"cancelled"})
    print("PASS local DAG rehearsal: pending/rejected/cancelled/skipped gate, prior job failure and rerun suppress requests")


if __name__ == "__main__":
    verify()
