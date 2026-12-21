"""Stage only reviewed slices of publisher recipes, not whole packs or their scripts."""
import json
from pathlib import Path
from zipfile import ZipFile
from blind_score import TRUTH, MOD
import importlib.util


def node_capture(archive, member):
    src=Path(__file__).with_name("verify-pack-releases.py")
    mod=importlib.util.module_from_spec(spec:=importlib.util.spec_from_file_location("recipe_sources",src))
    spec.loader.exec_module(mod)
    return mod.read_as_published(archive,member)


def need(ok, reason):
    if not ok: raise ValueError(reason)


def dump(out, payload):
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open("x") as handle:
        json.dump(payload,handle,separators=(",",":"))


def fixture(game, variant, release=None, *, memory=False):
    spec=TRUTH[variant]
    dump(game/"cross-pack-fixture.json",{k:spec[k] for k in ("recipe","input","input_per","output","output_per")} |
         {"variant":variant,"pack_file":spec["file"]} | ({"memory":True} if memory else {}))
    if variant=="base":
        return
    original=TRUTH["base"]["recipe"]
    replacement={"type":MOD["type"],"input":{"tag":MOD["tag"],"count":spec["input_per"]},
                 "output":{"id":spec["output"],"count":spec["output_per"]}}
    # The committed factual projection is checked against the locked release by verify-pack-releases.py.
    # Optional, keyless stage testing can also replay the actual original archive again.
    if release is not None:
        import hashlib
        with release.open("rb") as stream:
            need(hashlib.file_digest(stream,"sha256").hexdigest()==spec["archive_sha256"],"publisher_bytes")
        with ZipFile(release) as z:
            events=node_capture(z,"overrides/kubejs/server_scripts/mods/Mekanism/ore_processing.js")
        need(original in events["removed"] and replacement==events["added"][spec["recipe"]],"published_slice_changed")
    root=game/"published-recipe-slice"
    dump(root/"pack.mcmeta",{"pack":{"pack_format":48,"description":"Thin comparison of the published ore rule"}})
    def dest(id):
        mod,p=id.split(":",1)
        return root/"data"/mod/"recipe"/(p+".json")
    # The full pack removes this original via KubeJS. On the thin client, a condition
    # does the same native datapack removal; both cases are re-qualified in RecipeManager.
    dump(dest(original),{"neoforge:conditions":[{"type":"neoforge:false"}],"type":MOD["type"],
         "input":{"tag":MOD["tag"],"count":1},"output":{"id":TRUTH["base"]["output"],"count":1}})
    dump(dest(spec["recipe"]),replacement)
