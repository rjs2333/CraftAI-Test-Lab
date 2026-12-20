"""Check inputs and actual integrated world without uploading raw evidence."""
import json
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
        fail("expected_pinned_neoforge_not_observed")
    if "Starting integrated minecraft server version 1.21.1" not in log:
        fail("integrated_world_not_observed")
    if not re.search(r"\[Server thread/INFO\].* joined the game", log):
        fail("local_player_entry_not_observed")
    found = {s.casefold() for s in re.findall(r'Found mod file "([^"]+\.jar)"', log)}
    staged_present = sum(f.name.casefold() in found for f in files)
    if staged_present < 400:
        fail("mod_presence_threshold_not_met")
    count = len(files) - int((run / "mods" / "ci-smoke.jar").is_file())
    print(json.dumps({"atm10":"8.7","neoforge":"21.1.268","pack_jars_staged":count,
                      "staged_jars_seen_by_loader":staged_present,"local_player_joined":True,
                      "new_world":1,"saved_chunks":True,"clean_exit":True}))
else:
    fail("unknown_gate")
