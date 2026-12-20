#!/usr/bin/env python3
"""Keyless process boundaries for actual GitHub push rehearsal and protected main middle job."""
import json
import os

import binding as b

REHEARSAL_REF="refs/heads/qa/craftai-recipe-live-read-diagnostics"
REHEARSAL_FILE=".github/workflows/craftai-recipe-live-read-rehearsal.yml"
REHEARSAL_BEFORE="88689662e845b60e1dfb68c7896850b41583c3cd"
PROTECTED_FILE=".github/workflows/craftai-recipe-live-read.yml"

# Deny if set at all, not based on contents. Include the old probe's CHECK_* aliases, deployed
# bag-gap names, planned recipe names, and direct model-provider aliases. Never log values.
FORBIDDEN={
    "APPROVED_PRIMARY_KEY","APPROVED_PRIMARY_URL","APPROVED_PRIMARY_MODEL",
    "APPROVED_BACKUP_KEY","APPROVED_BACKUP_URL","APPROVED_BACKUP_MODEL",
    "OPERATOR_RUN_GRANT","OPERATOR_RECIPE_RUN_GRANT","OPERATOR_BUDGET_APPROVED","OPERATOR_RECIPE_BUDGET_APPROVED",
    "MINEAI_RECIPE_RUN_GRANT","MINEAI_PROTECTED_RUN_GRANT","MINEAI_API_KEY","MINEAI_BACKUP_API_KEY",
    "MINEAI_PROTECTED_BASE_URL","MINEAI_PROTECTED_MODEL","MINEAI_API_BASE_URL","MINEAI_MODEL",
    "MINEAI_BACKUP_API_BASE_URL","MINEAI_BACKUP_MODEL","MINEAI_ENDPOINTS","OPENAI_API_KEY","ANTHROPIC_API_KEY",
    "CHECK_KEY","CHECK_URL","CHECK_MODEL",
}


def keyless(e):
    b.need(not FORBIDDEN.intersection(e), "provider_alias_in_keyless_job")
    b.need(e.get("GITHUB_ACTIONS")=="true" and e.get("RUNNER_ENVIRONMENT")=="github-hosted"
           and e.get("RUNNER_DEBUG")!="1", "not_the_reviewed_hosted_job")


def event(e):
    # Actual read-only platform event file, never overridden by the workflow steps.
    with os.fdopen(os.open(e["GITHUB_EVENT_PATH"],os.O_NOFOLLOW|os.O_RDONLY),"rb") as f:
        raw=f.read(262145)
    b.need(0<len(raw)<=262144,"bad_push_event_file")
    return json.loads(raw)


def rehearsal(e,phase,*,payload=None):
    keyless(e)
    b.need(phase in ("first","middle","last") and e.get("GITHUB_JOB")==phase
           and e.get("GITHUB_EVENT_NAME")=="push" and e.get("GITHUB_REF")==REHEARSAL_REF
           and e.get("GITHUB_WORKFLOW_REF")==b.REPO+"/"+REHEARSAL_FILE+"@"+REHEARSAL_REF
           and e.get("GITHUB_SHA")==e.get("GITHUB_WORKFLOW_SHA"),"wrong_rehearsal_context")
    actual=event(e) if payload is None else payload
    b.need(type(actual) is dict and actual.get("before")==REHEARSAL_BEFORE and actual.get("after")==e.get("GITHUB_SHA")
           and actual.get("created") is False and actual.get("forced") is False and actual.get("deleted") is False
           and actual.get("ref")==REHEARSAL_REF,"not_the_reviewed_fast_forward")
    return b.current_scope(e)


def protected_middle(e):
    keyless(e)
    b.need(e.get("GITHUB_JOB")=="middle" and e.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
           and e.get("GITHUB_REF")=="refs/heads/main" and e.get("OPERATOR_APPROVAL_GATE")=="success"
           and e.get("GITHUB_WORKFLOW_REF")==b.REPO+"/"+PROTECTED_FILE+"@refs/heads/main"
           and e.get("APPROVED_REVIEWED_SHA")==e.get("GITHUB_SHA")==e.get("GITHUB_WORKFLOW_SHA"),"bad_native_job")
    return b.current_scope(e)
