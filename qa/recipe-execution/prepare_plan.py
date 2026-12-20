#!/usr/bin/env python3
"""Convert one already graded selection into a separate, explicit fixture execution ticket."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re


PROOF="bccfa264618b74c69a2d85fc8af6f1ba8fd846284f1d2dfe4b70c4fea489e288"
CHOSEN="minecraft:iron_nugget"
OLD_OBS="obs_155dc07f9fa21b968d6e1d2f"


def plan(proof, launch, permission, operator_authorized, *, qualification=False):
    if operator_authorized is not True or not re.fullmatch(r"[a-f0-9]{16}", launch) or not re.fullmatch(r"[a-f0-9]{32}",permission):
        raise ValueError("a separate explicit fixture authorization and new launch are required")
    if len(proof)>4096 or hashlib.sha256(proof).hexdigest()!=PROOF:
        raise ValueError("wrong or altered historical evidence")
    old=json.loads(proof)
    assert old["write_authorization"] is False and old["live_execution"] is False
    assert old["source_workflow"]["run_id"]==50623123375
    selected=next(s for s in old["selections"] if s["case"]=="replacement")
    if (selected["historical_observation_id"],selected["machine_ref"],selected["input_id"])!=(OLD_OBS,"enrichment_bench",CHOSEN):
        raise ValueError("historical selection is inconsistent")
    props={"kind":"isolated-qualification-only-v1" if qualification else "authorized-fixture-selection-replay-v1",
           "source_proof":PROOF,"action":"produce_once",
           "machine_ref":selected["machine_ref"],"input_id":selected["input_id"],
           "historical_observation":selected["historical_observation_id"],"target_launch":launch,"permit_id":permission}
    return "".join(f"{key}={value}\n" for key,value in props.items()).encode("ascii")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--proof",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--launch",required=True)
    p.add_argument("--permit",required=True)
    p.add_argument("--explicitly-authorize-one-isolated-fixture-action",action="store_true")
    a=p.parse_args()
    if not a.proof.is_file() or a.proof.is_symlink() or a.proof.stat().st_size>4096:
        raise SystemExit("not the bounded historic selection proof")
    raw=plan(a.proof.read_bytes(),a.launch,a.permit,a.explicitly_authorize_one_isolated_fixture_action)
    with os.fdopen(os.open(a.out,os.O_NOFOLLOW|os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    print(hashlib.sha256(raw).hexdigest())


if __name__=="__main__":
    main()
