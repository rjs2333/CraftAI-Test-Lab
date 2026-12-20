#!/usr/bin/env python3
"""One approved replay of one exact already-closed native locator artifact. No game."""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import locator_seam_capture as proof
import locator_seam_model as trial
import native_study as n
import protected_study as p

PATH=".github/workflows/craftai-learning-locator-replay.yml"
SOURCE={"repo":n.REPO,"run":"50634533833","commit":"8f385b8d1270e46aa9db18b14869b9fa236ee370",
        "attempt":1,"schema":n.VERSION,"profile":"locator-seam"}
ARTIFACT=17369875819
ARTIFACT_NAME="craftai-locator-seam-snapshots-50634533833"
ZIP_SHA="2691b2f10b9723328b3eefade1990c8b1fb6c476a18e19f09d908fa1bc021fe1"
SNAPSHOT_SHA="77ef7b86718d9e6daa9c897e6b5083a82b7d9034bcb33d4085e5e675008b0ee5"
MODE="locator-closed-proof-replay/v1"
EXACT_GRANT="OPERATOR_LOCATOR_REPLAY_RUN_GRANT"


def scope(job,e=None):
    e=os.environ if e is None else e
    sha=e.get("GITHUB_SHA","")
    run=e.get("GITHUB_RUN_ID","")
    n.need(job in ("source","model") and e.get("GITHUB_JOB")==job and e.get("GITHUB_ACTIONS")=="true"
           and e.get("RUNNER_ENVIRONMENT")=="github-hosted" and e.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
           and e.get("GITHUB_REPOSITORY")==n.REPO and e.get("GITHUB_REF")=="refs/heads/main"
           and e.get("GITHUB_WORKFLOW_REF")==f"{n.REPO}/{PATH}@refs/heads/main"
           and e.get("GITHUB_RUN_ATTEMPT")=="1" and e.get("OPERATOR_APPROVAL_GATE")=="success"
           and e.get("OPERATOR_LOCATOR_REPLAY_BUDGET_APPROVED")=="true" and e.get("RUNNER_DEBUG")!="1"
           and re.fullmatch(r"[a-f0-9]{40}",sha) and sha==e.get("GITHUB_WORKFLOW_SHA")==e.get("APPROVED_REVIEWED_SHA")
           and re.fullmatch(r"[1-9][0-9]{0,19}",run) and run!=SOURCE["run"],"scope")
    if job=="source":
        n.need(not any(k in e for k in (*n.KEYS,EXACT_GRANT,"MINEAI_LOCATOR_REPLAY_RUN_GRANT",
                                      "REPLAY_ACTIONS_TOKEN")),"source_key_present")
    else:
        n.need(e.get(EXACT_GRANT)==f"{run}:{sha}" and not any(k in e for k in (
               "OPERATOR_LOCATOR_RUN_GRANT","MINEAI_LOCATOR_RUN_GRANT","OPERATOR_LEARNING_RUN_GRANT",
               "MINEAI_LEARNING_RUN_GRANT","OPERATOR_NOTEBOOK_RUN_GRANT","MINEAI_NOTEBOOK_RUN_GRANT",
               "REPLAY_ACTIONS_TOKEN","GH_TOKEN")),"separate_replay_grant")
    return {"repo":n.REPO,"run":run,"commit":sha,"attempt":1,"mode":MODE}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def bounded(file,cap):
    with os.fdopen(os.open(file,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
        data=f.read(cap+1)
    n.need(0<len(data)<=cap,"file")
    return data


def valid_meta(run,artifact):
    n.need(run.get("id")==int(SOURCE["run"]) and type(run["id"]) is int and run.get("head_sha")==SOURCE["commit"]
           and type(run.get("run_attempt")) is int and run["run_attempt"]==1 and run.get("status")=="completed"
           and run.get("event")=="workflow_dispatch" and run.get("head_branch")=="main"
           and run["repository"]["full_name"]==SOURCE["repo"],"run")
    bound=artifact.get("workflow_run",{})
    n.need(type(artifact.get("id")) is int and artifact["id"]==ARTIFACT and artifact.get("name")==ARTIFACT_NAME
           and artifact.get("expired") is False and artifact.get("digest")=="sha256:"+ZIP_SHA
           and type(bound.get("id")) is int and bound["id"]==int(SOURCE["run"])
           and bound.get("head_sha")==SOURCE["commit"] and bound.get("head_branch")=="main"
           and type(run["repository"].get("id")) is int
           and type(bound.get("repository_id")) is type(bound.get("head_repository_id")) is int
           and bound["repository_id"]==bound["head_repository_id"]==run["repository"]["id"],"artifact")


def source_bytes(source_zip):
    n.need(digest(source_zip)==ZIP_SHA,"zip")
    with ZipFile(BytesIO(source_zip)) as z:
        members=z.infolist()
        n.need(len(members)==1 and members[0].filename=="snapshots.json" and not members[0].is_dir()
               and not members[0].flag_bits&1 and members[0].compress_type in (ZIP_DEFLATED,ZIP_STORED)
               and 0<members[0].file_size<=8192,"archive_member")
        raw=z.read(members[0])
    checked_snapshot(raw)
    return raw


def checked_snapshot(raw):
    n.need(digest(raw)==SNAPSHOT_SHA,"snapshot")
    out=proof.decode(raw,SOURCE)
    n.need(out["triad"]["verified_native_save"] is True and out["revocation"]["lookup_executed"] is False
           and out["revocation"]["last_read_seq"]==3,"not_closed_and_revoked")
    return out


def receipt(run_scope):
    return {"mode":MODE,"replay":run_scope,"source":SOURCE,"artifact_id":ARTIFACT,
            "archive_sha256":ZIP_SHA,"snapshot_sha256":SNAPSHOT_SHA,
            "verified_native_save":True,"verified_native_denial":True}


def save(path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def verify(args):
    run_scope=scope("source")
    raw_run=json.loads(bounded(args.run,32768),object_pairs_hook=n.unique)
    raw_artifact=json.loads(bounded(args.artifact,16384),object_pairs_hook=n.unique)
    valid_meta(raw_run,raw_artifact)
    raw=source_bytes(bounded(args.archive,16384))
    result=n.encoded(receipt(run_scope))
    args.out.mkdir(mode=0o700)
    save(args.out/"snapshots.json",raw)
    save(args.out/"receipt.json",result)
    print(digest(result))


def sealed_bundle(root,sha,current):
    n.need(root.is_dir() and not root.is_symlink() and {x.name for x in root.iterdir()}
           =={"receipt.json","snapshots.json"},"handoff_files")
    got=bounded(root/"receipt.json",4096)
    expect=n.encoded(receipt(current))
    n.need(re.fullmatch(r"[a-f0-9]{64}",sha) and digest(got)==sha and got==expect,"replay_receipt")
    return checked_snapshot(bounded(root/"snapshots.json",8192))


def model(args):
    calls=None
    try:
        current=scope("model")
        bundle=sealed_bundle(args.input,args.sha,current)
        # Exclusive scope claim before contacting any backend. No hidden health check.
        save(args.fence,n.encoded(current))
        model,send=p.transport(diagnose=True)
        calls=p.Calls(send,max_total=trial.MAX_TOTAL)
        result=trial.evaluate(calls,model,bundle)
        print(json.dumps(result,separators=(",",":")))
        if result["result"]!="verified_text_locator_reuse":
            raise SystemExit(1)
    except Exception as error:
        print(json.dumps(trial.failed_closed(error,calls),separators=(",",":")))
        raise SystemExit(1) from None


def main():
    cli=argparse.ArgumentParser()
    phase=cli.add_subparsers(dest="phase",required=True)
    source=phase.add_parser("verify-source")
    for x in ("run","artifact","archive","out"):
        source.add_argument("--"+x,type=Path,required=True)
    replay=phase.add_parser("model")
    replay.add_argument("--input",type=Path,required=True)
    replay.add_argument("--sha",required=True)
    replay.add_argument("--fence",type=Path,required=True)
    args=cli.parse_args()
    if args.phase=="model":
        model(args)
    else:
        try:
            verify(args)
        except Exception:
            raise SystemExit("REJECTED exact archived native source unavailable or invalid") from None


if __name__=="__main__":
    main()
