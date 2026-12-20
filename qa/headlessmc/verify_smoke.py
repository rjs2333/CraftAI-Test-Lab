"""A green launcher exit alone is not a passing smoke."""
import gzip
import json
import sys
from pathlib import Path


def verify(run):
    saves = list((run / "saves").glob("*/level.dat"))
    if len(saves) != 1:
        return "expected_exactly_one_new_save"
    data = saves[0]
    try:
        with gzip.open(data, "rb") as level:
            if level.read(1) != b"\x0a":
                return "invalid_world_root"
    except (EOFError, OSError):
        return "unreadable_world_data"
    regions = list((data.parent / "region").glob("r.*.*.mca"))
    if not any(r.stat().st_size > 8192 for r in regions):
        return "no_generated_chunks_on_disk"
    log = (run / "logs" / "latest.log").read_text(errors="replace")
    if "Stopping server" not in log or "Saving chunks for level" not in log:
        return "missing_clean_save_shutdown_markers"
    return None


if __name__ == "__main__":
    failure = verify(Path(sys.argv[1]))
    if failure:
        raise SystemExit(f"FAIL {failure}")
    print(json.dumps({"new_world": 1, "saved_chunks": True, "save_shutdown_log": True}))
