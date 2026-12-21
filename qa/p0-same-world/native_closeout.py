"""Use existing live runner's native NBT/Anvil helpers to close the P0 QA trace."""
import argparse
import json
import re
import sys
from pathlib import Path

import score as oracle


CHEST = "minecraft:chest"


def verify_saved_chest(world, point, target, region, named_block):
    """count the exact vanilla chest contents from independently opened chunk NBT"""
    oracle.require(type(point) is tuple and len(point) == 3 and
                   all(type(v) is int and abs(v) < 29_999_900 for v in point) and -64 <= point[1] < 320,
                   "saved_chest_coordinates")
    x, _, z = point
    chunk = region(world, x // 16, z // 16)
    oracle.require(named_block(chunk, point) == CHEST, "saved_chest_block")
    entries = chunk.get("block_entities")
    oracle.require(type(entries) is list and len(entries) <= 1024, "saved_block_entities")
    found = [e for e in entries if type(e) is dict and tuple(e.get(k) for k in "xyz") == point]
    oracle.require(len(found) == 1 and found[0].get("id") == CHEST, "saved_chest_entity")
    items = found[0].get("Items")
    oracle.require(type(items) is list and len(items) <= 27, "saved_chest_items")
    seen = set()
    count = 0
    for entry in items:
        oracle.require(type(entry) is dict, "saved_chest_slot")
        slot, item, quantity = (entry.get(k) for k in ("Slot", "id", "count"))
        oracle.require(type(slot) is int and 0 <= slot < 27 and slot not in seen and
                       type(item) is str and type(quantity) is int and 1 <= quantity <= 64,
                       "saved_chest_slot")
        seen.add(slot)
        if item == target and entry.get("components", {}) == {}:
            count += quantity
    return count


def checked_report(fixture, game, nonce, chest_pos, frames, process_status,
                   *, nbt, region, named_block, not_locked):
    """Call only after the existing client session proof and normal shutdown."""
    oracle.require(type(process_status) is int and process_status == 0, "client_did_not_exit_cleanly")
    game = Path(game)
    oracle.require(game.is_absolute() and game.is_dir() and game.resolve()==game and
                   re.fullmatch(r"[a-f0-9]{16}",nonce) is not None,
                   "invalid_native_run")
    oracle.require(type(frames) is list and frames and type(frames[0]) is dict
                   and frames[0].get("event") == "open" and all(
                       type(x) is dict and x.get("event") != "close" for x in frames),
                   "invalid_native_receipts")
    scope = frames[0].get("scope")
    oracle.require(scope in ([f"craftai-p0-{nonce}",nonce],[f"locator-single-isolated-{nonce}",nonce]),
                   "native_world_identity")
    saves = game / "saves"
    world = saves / scope[0]
    lock = world / "session.lock"
    oracle.require(saves.resolve()==saves and world.is_dir() and world.resolve()==world and
                   [p.name for p in saves.iterdir() if p.is_dir()] == [scope[0]] and
                   lock.is_file() and not lock.is_symlink() and not_locked(lock), "native_world_closed")
    data = nbt(world / "level.dat")["Data"]
    oracle.require(data.get("LevelName") == scope[0] and data.get("GameType") == 1 and
                   data.get("allowCommands") in (0,False) and
                   data["WorldGenSettings"]["dimensions"]["minecraft:overworld"]["generator"]["type"] == "minecraft:flat",
                   "p0_saved_world")
    cfg = fixture["delivery"]
    count = verify_saved_chest(world, chest_pos, cfg["item"], region, named_block)
    oracle.require(not_locked(lock), "native_world_closed")
    closed = {"event":"close","scope":scope,"seq":len(frames),"tick":frames[-1]["tick"],
              "container":cfg["sink"],"item":cfg["item"],"saved_count":count,
              "save_verified":True,"exit_ok":True}
    return oracle.score(fixture,[*frames,closed])


def with_workshop_runner(fixture, game, nonce, chest_pos, frames, process_status):
    """Entry point beside the staged modules from existing .268 verify-shared.py."""
    from read_native import nbt, not_locked
    from layout_native import get_chunk, named_block
    return checked_report(fixture,game,nonce,chest_pos,frames,process_status,
                          nbt=nbt,region=get_chunk,named_block=named_block,not_locked=not_locked)


def close_workshop(workshop, stage, game, nonce, bundle, proof):
    # Explicit dependencies on the already staged, reviewed helpers from the one-client runner.
    sys.path[:0] = [str(workshop), str(stage)]
    from client_session import proof_present
    oracle.require(proof_present(proof), "client_did_not_exit_cleanly")
    oracle.require(bundle.is_file() and not bundle.is_symlink() and
                   0 < bundle.stat().st_size <= 128 * 1024, "invalid_native_bundle")
    payload = json.loads(bundle.read_text())
    oracle.require(type(payload) is dict and
                   set(payload) == {"chest", "frames", "observation", "diagnosis_lua"}, "invalid_native_bundle")
    observations = payload["observation"]
    oracle.require(type(observations) is list and all(type(row) is dict for row in observations)
                   and [row.get("stage") for row in observations] ==
                   ["STOCK", "IN_FLIGHT", "READY", "BLOCKED"] and all(
                       row.get("tool") == "workshop.production.observe" for row in observations),
                   "missing_native_lua_observations")
    diagnostics = payload["diagnosis_lua"]
    oracle.require(type(diagnostics) is list and len(diagnostics) == 18 and
                   [row.get("case_index") for row in diagnostics] ==
                   [0]*4+[1]*5+[2]*4+[3]*5 and all(
                       row.get("tool") == "workshop.production.diagnose" for row in diagnostics),
                   "missing_native_lua_diagnosis")
    oracle.require(type(payload["chest"]) is list, "saved_chest_coordinates")
    fixture = json.loads(Path(__file__).with_name("fixture.json").read_text())
    report = with_workshop_runner(fixture, game, nonce, tuple(payload["chest"]), payload["frames"], 0)
    return report | {"lua_observation_stages":[row["stage"] for row in observations], "lua_diagnose_calls":len(diagnostics)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("workshop", "stage", "game", "bundle", "proof"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--nonce", required=True)
    args = parser.parse_args()
    try:
        report = close_workshop(args.workshop.resolve(strict=True), args.stage.resolve(strict=True),
                                args.game.resolve(strict=True), args.nonce,
                                args.bundle.absolute(), args.proof.absolute())
    except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
        parser.exit(1, "P0 native closeout failed: " + str(exc) + "\n")
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
