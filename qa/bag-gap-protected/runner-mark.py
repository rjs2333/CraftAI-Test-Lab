"""Non-secret, non-stable per-run marker for the three separate hosted runners."""
import hashlib
import os
from pathlib import Path
import re
import sys

boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
run = os.environ["GITHUB_RUN_ID"]
commit = os.environ["GITHUB_SHA"]
parents = sys.argv[1:]
if not (re.fullmatch(r"[0-9a-f-]{36}",boot) and re.fullmatch(r"[1-9][0-9]{0,19}",run)
        and re.fullmatch(r"[0-9a-f]{40}",commit)
        and len(parents) <= 2 and len(set(parents)) == len(parents)
        and all(re.fullmatch(r"[0-9a-f]{64}", value) for value in parents)):
    raise SystemExit("unverified runner mark")
mark = hashlib.sha256(f"bag-protected-v1/{run}/{commit}/{boot}".encode()).hexdigest()
if mark in parents:
    raise SystemExit("runner reused in one protected flow")
with open(os.environ["GITHUB_OUTPUT"],"a") as output:
    output.write("mark=" + mark + "\n")
print("PASS current runner distinct from validated prior jobs")
