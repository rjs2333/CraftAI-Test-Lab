"""Check the pack, integrated world, saved chunks and named client captures."""
import json
import os
import re
import sys
from pathlib import Path

from verify_smoke import verify


def fail(label):
    raise SystemExit("FAIL " + label)


run = Path(sys.argv[1])
mode = sys.argv[2]
files = list((run / "mods").glob("*.jar"))
if mode == "stage":
    if len(files) != 494 or (run / "saves").exists() or (run / "servers.dat").exists():
        fail("unexpected_pack_stage")
    print(json.dumps({"official_pack_staged_jars": len(files)}))
elif mode == "saved":
    reason = verify(run)
    if reason:
        fail(reason)
    log = (run / "logs" / "latest.log").read_text(errors="replace")
    if "NeoForge mod loading, version 21.1.268, for MC 1.21.1" not in log:
        detected = re.search(r"NeoForge mod loading, version ([0-9.]+),", log)
        if detected:
            print("Observed NeoForge", detected[1], file=sys.stderr)
        fail("expected_pinned_neoforge_not_observed")
    if "Starting integrated minecraft server version 1.21.1" not in log:
        fail("integrated_world_not_observed")
    if not re.search(r"\[Server thread/INFO\].* joined the game", log):
        fail("local_player_entry_not_observed")
    found = {s.casefold() for s in re.findall(r'Found mod file "([^"]+\.jar)"', log)}
    staged_present = sum(f.name.casefold() in found for f in files)
    if staged_present < 400:
        fail("mod_presence_threshold_not_met")
    captures = [run / "screenshots" / name for name in ("world.png", "inventory.png")]
    for capture in captures:
        if not capture.is_file() or capture.is_symlink():
            fail("missing_" + capture.name)
        with capture.open("rb") as image:
            if image.read(8) != b"\x89PNG\r\n\x1a\n":
                fail("invalid_" + capture.name)
    if captures[0].read_bytes() == captures[1].read_bytes():
        fail("identical_frames")
    count = len(files) - int((run / "mods" / "ci-smoke.jar").is_file())
    print(json.dumps({"atm10":"8.7","neoforge":"21.1.268","pack_jars_staged":count,
                      "staged_jars_seen_by_loader":staged_present,"local_player_joined":True,
                      "new_world":1,"saved_chunks":True,"clean_exit":True,
                      "screenshots":[p.name for p in captures],
                      "run_id":os.environ.get("GITHUB_RUN_ID"),"commit":os.environ.get("GITHUB_SHA")}))
else:
    fail("unknown_gate")
