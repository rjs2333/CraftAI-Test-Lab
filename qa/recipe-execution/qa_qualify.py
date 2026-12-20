#!/usr/bin/env python3
"""Only the reviewed Test-Lab branch event may mint a runner-local qualification plan."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess

from prepare_plan import plan,PROOF

REPO="rjs2333/CraftAI-Test-Lab"
REF="refs/heads/qa/craftai-recipe-execution-once"
FILE=".github/workflows/craftai-recipe-execution-once.yml"
BEFORE="cbb8ddb209366e6f24cd9d1d33abaa272213e59d"
DENY={"APPROVED_PRIMARY_KEY","APPROVED_PRIMARY_URL","APPROVED_PRIMARY_MODEL","APPROVED_BACKUP_KEY",
      "OPERATOR_RUN_GRANT","OPERATOR_RECIPE_RUN_GRANT","MINEAI_RECIPE_RUN_GRANT","MINEAI_PROTECTED_RUN_GRANT",
      "MINEAI_API_KEY","MINEAI_BACKUP_API_KEY","MINEAI_PROTECTED_BASE_URL","MINEAI_PROTECTED_MODEL",
      "MINEAI_API_BASE_URL","MINEAI_MODEL","MINEAI_BACKUP_API_BASE_URL","MINEAI_BACKUP_MODEL","MINEAI_ENDPOINTS",
      "OPENAI_API_KEY","ANTHROPIC_API_KEY","CHECK_KEY","CHECK_URL","CHECK_MODEL"}


def need(ok, text):
    if not ok:
        raise ValueError(text)


def context(e,event,parent,head,changed):
    want=e.get("GITHUB_SHA","")
    run=e.get("GITHUB_RUN_ID","")
    need(not DENY.intersection(e),"provider_or_paid_grant_alias")
    need(e.get("GITHUB_ACTIONS")=="true" and e.get("RUNNER_ENVIRONMENT")=="github-hosted"
         and e.get("RUNNER_DEBUG")!="1" and e.get("GITHUB_EVENT_NAME")=="push"
         and e.get("GITHUB_REPOSITORY")==REPO and e.get("GITHUB_REF")==REF and e.get("GITHUB_JOB")=="qualify"
         and e.get("GITHUB_WORKFLOW_REF")==f"{REPO}/{FILE}@{REF}" and want==e.get("GITHUB_WORKFLOW_SHA")
         and e.get("GITHUB_RUN_ATTEMPT")=="1" and re.fullmatch(r"[1-9][0-9]{0,19}",run)
         and re.fullmatch(r"[a-f0-9]{40}",want),"wrong_qualification_job")
    need(event.get("before")==parent==BEFORE and event.get("after")==head==want and event.get("ref")==REF
         and event.get("repository",{}).get("full_name")==REPO and event.get("created") is False
         and event.get("forced") is False and event.get("deleted") is False
         and changed==f"A\t{FILE}","not_the_reviewed_single_ref_advance")
    return run


def trusted():
    e=os.environ
    ev=Path(e["GITHUB_EVENT_PATH"])
    need(ev.is_file() and not ev.is_symlink() and 0<ev.stat().st_size<262145,"bad_event_file")
    root=Path(e["GITHUB_WORKSPACE"]).resolve(strict=True)
    def git(*argv):
        return subprocess.check_output(["git","-C",str(root),*argv],text=True,stderr=subprocess.DEVNULL).rstrip("\n")
    run=context(e,json.loads(ev.read_text()),git("show","-s","--format=%P","HEAD"),git("rev-parse","HEAD"),
                git("diff","--name-status",BEFORE,"HEAD","--",FILE))
    return Path(e["RUNNER_TEMP"]).resolve(strict=True)/f"craftai-exec-proof-{run}"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase",choices=("prepare","ingress"))
    p.add_argument("--proof",type=Path)
    a=p.parse_args()
    base=trusted()
    ticket=base/"plan"
    ledger=base/"ledger"
    if a.phase=="prepare":
        need(a.proof is not None and a.proof.is_file() and not a.proof.is_symlink()
             and 0<a.proof.stat().st_size<=4096,"missing_source_proof")
        raw=a.proof.read_bytes()
        need(hashlib.sha256(raw).hexdigest()==PROOF,"wrong_source_proof")
        launch=secrets.token_hex(8)
        payload=plan(raw,launch,secrets.token_hex(16),True,qualification=True)
        base.mkdir(mode=0o700)  # Same event/runner can't prepare a second time.
        ledger.mkdir(mode=0o700)
        with ticket.open("xb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        print(f"{base}\n{hashlib.sha256(payload).hexdigest()}\n{launch}")
    else:
        need(Path(os.environ["CRAFTAI_EXEC_PLAN"])==ticket and ticket.resolve(strict=True)==ticket
             and Path(os.environ["CRAFTAI_EXEC_LEDGER"])==ledger and ledger.resolve(strict=True)==ledger
             and 0<ticket.stat().st_size<2049 and not any(ledger.iterdir()),"wrong_or_used_qualification_ledger")
        raw=ticket.read_bytes()
        need(hashlib.sha256(raw).hexdigest()==os.environ["CRAFTAI_EXEC_PLAN_SHA"]
             and raw.startswith(b"kind=isolated-qualification-only-v1\n")
             and f'target_launch={os.environ["CRAFTAI_EXEC_LAUNCH"]}\n'.encode() in raw,
             "wrong_qualification_plan")


if __name__=="__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, subprocess.CalledProcessError):
        raise SystemExit("REJECTED isolated recipe execution qualification") from None
