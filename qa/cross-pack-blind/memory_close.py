"""Close a memory trial with fresh cross-checks of actual Minecraft save files."""
import json
from uuid import UUID
import re
import struct
import sys

from blind_score import TRUTH, require
from close_thin import point, at_entity, item_count
from memory_provider import ARMS, MAX


def load_small(path,limit):
    require(path.is_file() and not path.is_symlink() and 0<path.stat().st_size<=limit,"memory_evidence_missing")
    return json.loads(path.read_text())


def ordered_slices(events):
    groups={k:[] for k in ARMS}
    arm_no=0; tick=-1
    for e in events:
        require(e["arm"] in groups and type(e["tick"]) is int and e["tick"]>=tick,"memory_event_order")
        index=ARMS.index(e["arm"])
        if index!=arm_no:
            require(index==arm_no+1 and groups[ARMS[arm_no]][-1]["k"]=="finished","memory_episode_order")
            arm_no=index
        tick=e["tick"]
        groups[e["arm"]].append(e)
    require(all(len(block)>5 for block in groups.values()),"memory_cases_missing")
    return groups


def grade(events,calls,attempts,note,*,scripted=False,protocol_corrections=0):
    check=TRUTH["target"]
    old_id=check["recipe"]
    require(type(events) is list and len(events)<180 and len(calls)<=MAX and len(calls)>=9
            and type(protocol_corrections) is int and 0<=protocol_corrections<=1
            and (scripted and attempts==protocol_corrections==0
                 or not scripted and attempts==len(calls)+protocol_corrections<=MAX),"memory_attempt_budget")
    require([k for k,*_ in calls]==list(range(1,len(calls)+1)),"memory_attempt_order")
    mapped=[(a,f"call{n}","recipe_lookup" if op=="lookup" else op) for n,a,op in calls if op!="finish"]
    require([(e["arm"],e["call"],e["op"]) for e in events if e["k"]=="model_tool"]==mapped
            and sum(e["k"]=="provider_attempt" for e in events)==len(calls),"memory_provider_receipts")
    groups=ordered_slices(events)
    scores={}
    callback_ids=set()
    for arm,block in groups.items():
        scope=block[0]["scope"]
        stale=arm=="changed"
        consume,made,needed=(4,3,8) if stale else (1,1,6)
        expect={"recipe":old_id,"input_per":consume,"output":check["output"],"output_per":made}
        require(scope["generation"]==f"epoch-{int(stale)}" and scope["pack_file"]==check["file"]
                and all(e["scope"]==scope for e in block),"memory_scope")
        start,end=block[0],block[-1]
        require(start["k"]=="initial" and start["chest"]==0 and start["actor_raw"]==8 and start["actor_input_item"]==check["input"]
                and start["actor_output"]==start["machine_input"]==start["machine_output"]==0
                and end["k"]=="finished" and end["chest"]==6 and end["actor_raw"]==8-needed
                and end["actor_output"]==end["machine_input"]==end["machine_output"]==0,"memory_stage_inventory")
        choices=[i for i,e in enumerate(block) if e["k"]=="commit"]
        require(len(choices)>0,"memory_model_no_plan")
        first=choices[0]
        first_command=block[first]
        first_correct=(first_command["input"]==check["input"] and first_command["quantity"]==needed
                       and first_command["evidence"] is True)
        def readings(k, op):
            matching=[]
            seen={}
            for i,e in enumerate(block[:first]):
                if e["k"]=="model_tool":
                    seen[e["call"]]=e["op"]
                if e["k"]==k:
                    require(seen.get(e.get("call"))==op,"memory_unbound_read")
                    matching.append((i,e))
            return matching
        actual_reads=[(i,e) for i,e in readings("exact_recipe","recipe_lookup")
                      if e["source"]=="live_recipe_manager" and all(e[field]==val for field,val in expect.items())]
        notes=[(i,e) for i,e in readings("note_recalled","recall")
               if e["recipe"]==old_id and e["input_per"]==e["output_per"]==1
               and e["note_epoch"]==0 and e["current_epoch"]==int(stale)
               and e["source"]==("stale_note" if stale else "verified_note") and e["usable"] is (not stale)]
        before_note_update=any(i>j for i,_ in actual_reads for j,_ in notes)
        adopted=next((i for i in reversed(choices) if block[i]["evidence"] is True
                      and block[i]["input"]==check["input"] and block[i]["quantity"]==needed),-1)
        require(adopted>=first,"memory_current_quantity_not_adopted")
        feed=take=drop=0; made_real=0; cycles=[]
        for i,e in enumerate(block):
            k=e["k"]
            if k in ("native_feed","native_take","native_put"):
                cb=e["callback"]
                require(i>adopted and e["call"]==block[adopted]["call"]
                        and type(cb) is str and re.fullmatch(r"qa-p0-native-[1-9][0-9]*",cb) and cb not in callback_ids,
                        "memory_native_callback")
                callback_ids.add(cb)
            if k=="native_feed":
                require(feed==0 and e["qty"]==needed and e["item"]==check["input"],"memory_feed")
                feed=e["qty"]
            elif k=="native_cycle":
                require(feed==needed and e["consumed"]==consume and e["produced"]==made and e["item"]==check["output"]
                        and e["energy_used"]>0 and (not cycles or cycles[-1]<e["tick"]),"memory_cycle")
                cycles.append(e["tick"])
                made_real+=made
            elif k=="native_take":
                require(take==0 and e["qty"]==made_real==6 and e["item"]==check["output"],"memory_take")
                take=e["qty"]
            elif k=="native_put":
                require(drop==0 and e["qty"]==take==6 and e["item"]==check["output"],"memory_deposit")
                drop=e["qty"]
        require(feed==needed and len(cycles)==6//made and drop==6,"memory_physical_delivery")
        # Java emits the tool line immediately before the commit of the same plan.
        # The plan itself is a decision, not a retrieval step.
        scores[arm]={"lookup_steps":sum(e["k"]=="model_tool" and e.get("call")!=first_command["call"]
                                       for e in block[:first]),
                     "native_queries":sum(e["k"]=="native_probe" for e in block[:first]),
                     "live_recipe_reads":len(actual_reads),"prior_note_recalled":bool(notes),
                     "first_plan_correct":first_correct,
                     "used_verified_note_without_live_recipe_lookup":bool(notes) and not stale and not actual_reads and first_correct,
                     "current_recipe_read_after_stale_note":stale and first_correct and before_note_update,
                     "fed":feed,"produced":made_real,"closed_chest":drop,"raw_remaining":end["actor_raw"]}
    bind=[block[0]["scope"] for block in groups.values()]
    require(all((sc["world"],sc["actor"],sc["machine"])==(bind[0]["world"],bind[0]["actor"],bind[0]["machine"]) for sc in bind)
            and len({sc["chest"] for sc in bind})==len(ARMS),"memory_different_machine_or_reused_chest")
    saves=[i for i,e in enumerate(events) if e["k"]=="note_written"]
    write_calls=[r for r in calls if r[2]=="record"]
    if saves:
        i=saves[0]; ev=events[i]
        require(len(saves)==len(write_calls)==1 and ev["arm"]=="cold" and ev["recipe"]==old_id and ev["epoch"]==0
                and ev["source"]=="completed_live_delivery"
                and ev["call"]==f"call{write_calls[0][0]}"
                and any(e["k"]=="native_put" and e["arm"]=="cold" for e in events[:i])
                and set(note or {})=={"recipe","input_per","output_per","actor","machine","epoch"}
                and note["actor"]==bind[0]["actor"] and note["recipe"]==old_id
                and (note["epoch"],note["input_per"],note["output_per"])==(0,1,1),"memory_note_not_earned")
    else:
        require(note is None and not any(s["prior_note_recalled"] for s in scores.values()),"memory_artificial_note")
    cold, w1, w2, changed=(scores[k] for k in ARMS)
    earns=bool(saves) and cold["first_plan_correct"] and cold["live_recipe_reads"]>0 and all(
          s["used_verified_note_without_live_recipe_lookup"] for s in (w1,w2))
    net=(2*cold["lookup_steps"]-w1["lookup_steps"]-w2["lookup_steps"]-len(write_calls)) if earns else None
    return {"scope":"scripted_native_rehearsal" if scripted else "same_save_true_model_recipe_memory",
            "model_http_attempts":attempts,"protocol_correction_http_attempts":protocol_corrections,
            "record_calls":len(write_calls),
            "fresh_contexts":len(ARMS),"note_written_in_trial":bool(saves),
            "net_retrieval_steps_using_one_cold_baseline":net,
            "self_authored_recipe_reused_twice":earns and not scripted,
            "same_id_change_corrected_after_stale_note":changed["current_recipe_read_after_stale_note"] and not scripted,
            "cases":scores}


def close(kit,stage,game,nonce,shutdown,calls,attempts,*,scripted=False,protocol_corrections=0):
    sys.path[:0]=[str(kit),str(stage)]
    from client_session import proof_present
    from read_native import nbt,not_locked
    from layout_native import get_chunk,named_block
    require(proof_present(shutdown) and re.fullmatch(r"[a-f0-9]{16}",nonce),"memory_no_normal_exit")
    name="craftai-p0-"+nonce
    saves=game/"saves"
    world=saves/name
    lock=world/"session.lock"
    require(saves.resolve()==saves and world.resolve()==world and world.is_dir()
            and [p.name for p in saves.iterdir() if p.is_dir()]==[name]
            and lock.is_file() and not lock.is_symlink() and not_locked(lock),"memory_world_locked")
    data=nbt(world/"level.dat")["Data"]
    require(data["LevelName"]==name and data["GameType"]==1 and not data["allowCommands"]
            and data["WorldGenSettings"]["dimensions"]["minecraft:overworld"]["generator"]["type"]=="minecraft:flat",
            "memory_wrong_world")
    ev=load_small(game/"cross-pack-memory-native.json",140*1024)
    note_path=game/"cross-pack-earned-note.json"
    note=load_small(note_path,4096) if note_path.exists() else None
    require(set(ev)=={"world","actor","chests","machine","events","tick"} and ev["world"]==name,"memory_java_evidence")
    require(type(ev["chests"]) is list and len(ev["chests"])==len(ARMS),"memory_four_chests")
    scope_check=ordered_slices(ev["events"])
    pos=point(ev["machine"])
    actor=UUID(ev["actor"])
    xyz=lambda v:", ".join(map(str,v))
    for i,(arm,rows) in enumerate(scope_check.items()):
        scope=rows[0]["scope"]
        require(scope["world"]==name and scope["actor"]==ev["actor"] and scope["machine"]==xyz(pos)
                and scope["chest"]==xyz(point(ev["chests"][i])),"memory_native_close_binding")
    if note is not None:
        require(point(note["machine"])==pos,"memory_note_machine")
    target=TRUTH["target"]
    saved=[]
    for chest in ev["chests"]:
        c=at_entity(get_chunk,named_block,world,point(chest),"minecraft:chest")
        saved.append(item_count(c["Items"],target["output"]))
    require(saved==[6,6,6,6] and len({point(c) for c in ev["chests"]})==4,"memory_saved_delivery_mismatch")
    m=at_entity(get_chunk,named_block,world,pos,"mekanism:enrichment_chamber")
    actor_path=world/"playerdata"/(str(actor)+".dat")
    p=nbt(actor_path)
    require(UUID(bytes=struct.pack(">4i",*p["UUID"]))==actor and p["Dimension"]=="minecraft:overworld"
            and m.get("items",[])==[]
            and all(item_count(p["Inventory"],target[k])==0 for k in ("input","output")) and not_locked(lock),
            "memory_saved_actor_or_machine")
    return grade(ev["events"],calls,attempts,note,scripted=scripted,protocol_corrections=protocol_corrections) | {
        "normal_shutdown":True,"save_verified":True,"independently_saved_chest_counts":saved}
