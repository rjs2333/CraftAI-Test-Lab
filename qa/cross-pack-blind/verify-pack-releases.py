#!/usr/bin/env python3
"""Freeze publisher declarations; an eventual live RecipeManager check is still required."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
FACTS = json.loads((HERE/"recipe-facts.json").read_text())
SHARED = FACTS["shared"]
ORIGINAL = FACTS["base"]
TARGET = FACTS["target"]


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def zip_json(z, name):
    return json.loads(z.read(name))


def pack_mf(z, fact):
    m = zip_json(z, "manifest.json")
    mc = m["minecraft"]
    need(m["name"] == fact["pack"] and str(m["version"]) == fact["version"]
         and mc["version"] == SHARED["minecraft"]
         and {"id": SHARED["loader"], "primary": True} in mc["modLoaders"], "manifest_variant")
    pins = {x["projectID"]: x["fileID"] for x in m["files"] if x.get("required")}
    for p in (SHARED["mekanism"], SHARED["jei"]):
        need(pins.get(p["project"]) == p["file"], "shared_mod_pin")
    return pins


def resource(fact):
    mod, recipe = fact["recipe"].split(":", 1)
    return f"data/{mod}/recipe/{recipe}.json"


def expect(r, fact):
    need(r["type"] == SHARED["type"] and
         r["input"] == {"count": fact["input_per"], "tag": SHARED["tag"]} and
         r["output"] == {"count": fact["output_per"], "id": fact["output"]}, "recipe_not_as_locked")


def read_as_published(z, entry):
    p = subprocess.run(["node", str(HERE/"capture-ore-events.cjs")], input=z.read(entry), capture_output=True,
                       check=True, timeout=5)
    return json.loads(p.stdout)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for path in ("base", "target", "mekanism", "alltheores"):
        p.add_argument("--"+path, type=Path, required=True)
    args = p.parse_args()
    for f, digest in ((args.base, ORIGINAL["archive_sha256"]), (args.target, TARGET["archive_sha256"]),
                      (args.mekanism, SHARED["mekanism"]["sha256"]), (args.alltheores, TARGET["alltheores"]["sha256"])):
        need(sha(f) == digest, "archive bytes differ")
    cfg = "overrides/config/almostunified/unification/materials.json"
    with ZipFile(args.mekanism) as mek, ZipFile(args.alltheores) as ato, \
         ZipFile(args.base) as original, ZipFile(args.target) as target:
        expect(zip_json(mek, resource(ORIGINAL)), ORIGINAL)
        expect(zip_json(ato, resource(TARGET)), TARGET | {"input_per": 1, "output_per": 1})
        need(ORIGINAL["input"] in zip_json(mek, "data/c/tags/item/dirty_dusts/iron.json")["values"],
             "original_item_not_in_source_tag")
        need(TARGET["input"] in {v["id"] for v in zip_json(ato, "data/c/tags/item/dirty_dusts/iron.json")["values"]},
             "ato_item_not_in_source_tag")
        need(TARGET["output"] in zip_json(ato, "data/c/tags/item/dusts/iron.json")["values"],
             "ato_output_tag")
        before, after = pack_mf(original, ORIGINAL), pack_mf(target, TARGET)
        a = TARGET["alltheores"]
        need(a["project"] not in before and after.get(a["project"]) == a["file"], "ato_pack_membership")
        removals = read_as_published(original, "overrides/kubejs/server_scripts/recipe_removals.js")
        need(ORIGINAL["recipe"] not in removals["removed"], "original_removed")
        need(not any(n.endswith("/"+resource(ORIGINAL)) for n in original.namelist()), "original_resource_override")
        overlay = read_as_published(target, "overrides/kubejs/server_scripts/mods/Mekanism/ore_processing.js")
        need(ORIGINAL["recipe"] in overlay["removed"], "missing_published_replacement")
        patches = {k: v for k, v in overlay["added"].items() if v.get("type")==SHARED["type"]
                   and v.get("input", {}).get("tag") == SHARED["tag"]}
        need(set(patches) == {TARGET["recipe"]}, "ambiguous_published_enriching")
        expect(patches[TARGET["recipe"]], TARGET)
        base_priority = zip_json(original, cfg)["mod_priorities"]
        target_priority = zip_json(target, cfg)["mod_priorities"]
        need("mekanism" in base_priority and target_priority.index("alltheores") < target_priority.index("mekanism"),
             "output_unification_priority")
    print("PASS official release inputs, exact original recipe and actual ATM10 publisher event: base 1→1 / target 4→3")
    print("No live recipe manager, no game and no model invoked; verify live unique matches before any real run.")


if __name__ == "__main__":
    main()
