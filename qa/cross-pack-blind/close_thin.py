"""Independent Anvil plus player NBT check; no real status from Java stdout alone."""
import json
import re
import struct
import sys
from uuid import UUID
from blind_score import TRUTH, require, score_case


def point(raw):
    require(type(raw) is list and len(raw)==3 and all(type(v) is int and abs(v)<29_999_900 for v in raw)
            and -64<=raw[1]<320,"cross_close_position")
    return tuple(raw)


def at_entity(get_chunk, named_block, world, p, expected):
    x,_,z=p
    chunk=get_chunk(world,x//16,z//16)
    require(named_block(chunk,p)==expected,"cross_close_block")
    rows=[r for r in chunk["block_entities"] if tuple(r.get(k) for k in "xyz")==p]
    require(len(rows)==1 and rows[0].get("id")==expected,"cross_close_entity")
    return rows[0]


def item_count(rows, item):
    require(type(rows) is list and len(rows)<=128,"cross_close_inventory")
    total=0
    for r in rows:
        require(type(r) is dict and type(r.get("id")) is str and type(r.get("count")) is int
                and 1<=r["count"]<=64, "cross_close_slot")
        if r["id"]==item:
            require(r.get("components",{})=={},"cross_close_components")
            total+=r["count"]
    return total


def close(kit, stage, game, nonce, proof, variant, provider_calls, attempts):
    sys.path[:0]=[str(kit),str(stage)]
    from client_session import proof_present
    from read_native import nbt,not_locked
    from layout_native import get_chunk,named_block
    require(proof_present(proof) and re.fullmatch(r"[a-f0-9]{16}",nonce),"cross_normal_exit")
    name="craftai-p0-"+nonce
    saves=game/"saves";world=saves/name;lock=world/"session.lock"
    require(saves.resolve()==saves and world.is_dir() and world.resolve()==world
            and [row.name for row in saves.iterdir() if row.is_dir()]==[name]
            and lock.is_file() and not lock.is_symlink() and not_locked(lock),"cross_world_locked")
    data=nbt(world/"level.dat")["Data"]
    require(data.get("LevelName")==name and data.get("GameType")==1 and data.get("allowCommands") in (0,False)
            and data["WorldGenSettings"]["dimensions"]["minecraft:overworld"]["generator"]["type"]=="minecraft:flat",
            "cross_wrong_save")
    path=game/"cross-pack-native.json"
    require(path.is_file() and not path.is_symlink() and 0<path.stat().st_size<60*1024,"cross_native_trace_missing")
    receipt=json.loads(path.read_text())
    require(set(receipt)=={"scope","events","actor","chest","machine","tick"},"cross_native_trace_shape")
    scope,events=receipt["scope"],receipt["events"]
    require(scope["world"]==name and scope["actor"]==receipt["actor"],"cross_native_trace_world")
    translated=lambda op:"recipe_lookup" if op=="lookup" else op
    require([(row["call"],row["op"]) for row in events if row["k"]=="model_tool"]
            ==[(f"call{i}",translated(op)) for i,op in provider_calls]
            and sum(row["k"]=="provider_attempt" for row in events)==attempts==len(provider_calls)
            and 4<=attempts<=7,"cross_model_native_mismatch")
    ids = [r.get("callback") for r in events if r["k"] in {"native_feed","native_take","native_put"}]
    require(len(set(ids))==len(ids) and all(type(i) is str and re.fullmatch(r"qa-p0-native-[1-9][0-9]*",i) for i in ids),
            "cross_native_callback")
    actor=UUID(receipt["actor"])
    player=world/"playerdata"/(str(actor)+".dat")
    require(player.parent.resolve()==player.parent,"cross_native_actor_path")
    body=nbt(player)
    require(UUID(bytes=struct.pack(">4i",*body["UUID"]))==actor and body["Dimension"]=="minecraft:overworld",
            "cross_native_actor")
    target=TRUTH[variant]
    chest=at_entity(get_chunk,named_block,world,point(receipt["chest"]),"minecraft:chest")
    machine=at_entity(get_chunk,named_block,world,point(receipt["machine"]),"mekanism:enrichment_chamber")
    # Locked Mekanism ContainerType.ITEM writes lower-case 'items' only when nonempty.
    require(machine.get("items",[])==[] and not_locked(lock),"cross_machine_not_empty")
    events.append({"k":"closed_native","scope":scope,"tick":receipt["tick"],"source":"independent_anvil",
        "lock_released":True,"item":target["output"],"chest":item_count(chest["Items"],target["output"]),
        "actor_raw":item_count(body["Inventory"],target["input"]),"actor_output":item_count(body["Inventory"],target["output"]),
        "machine_input":0,"machine_output":0})
    return score_case({"leg":"base_cold" if variant=="base" else "target_cold","scope":scope,"events":events})
