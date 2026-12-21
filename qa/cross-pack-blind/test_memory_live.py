import copy
import json
from pathlib import Path
import tempfile
import unittest

from blind_score import TRUTH
from memory_close import grade
from memory_provider import ARMS, NAME, model_choice, request_row, w
from stage_fixture import fixture


def witness(*, save=True, cold_two=True):
    fact=TRUTH["target"]
    rows=[]; calls=[]; tick=0; callback=0
    for i,arm in enumerate(ARMS):
        scope={"pack_file":fact["file"],"world":"one_world","machine":"2, 4, 6","chest":f"{i}, 4, 9",
               "actor":"one_companion","generation":"epoch-1" if i==3 else "epoch-0"}
        def event(k,**kwargs):
            nonlocal tick
            tick+=1
            rows.append(dict(arm=arm,tick=tick,scope=scope.copy(),k=k,**kwargs))
        def op(name):
            n=len(calls)+1; code=f"call{n}"
            calls.append((n,arm,name))
            event("provider_attempt")
            if name!="finish":
                event("model_tool",op="recipe_lookup" if name=="lookup" else name,call=code)
            return code
        changed=i==3
        recipe={"input_per":4 if changed else 1,"output_per":3 if changed else 1,
                "recipe":fact["recipe"],"output":fact["output"]}
        event("initial",source="native_game",machine_type="mekanism:enrichment_chamber",
              actor_raw=8,actor_input_item=fact["input"],actor_output=0,machine_input=0,machine_output=0,chest=0,energy=120)
        if save and i:
            j=op("recall")
            event("native_probe",call=j,kind="current_machine_scope")
            event("note_recalled",call=j,note_epoch=0,current_epoch=int(changed),usable=not changed,
                  source="stale_note" if changed else "verified_note",recipe=fact["recipe"],
                  output=fact["output"],input_per=1,output_per=1)
        if i==0 and cold_two:
            j=op("inspect")
            event("native_probe",call=j)
        if not save or i in (0,3):
            j=op("lookup")
            event("native_probe",call=j)
            event("exact_recipe",call=j,source="live_recipe_manager",**recipe)
        qty=6//recipe["output_per"]*recipe["input_per"]
        act=op("make")
        event("commit",call=act,input=fact["input"],quantity=qty,evidence=True)
        callback+=1
        event("native_feed",call=act,callback=f"qa-p0-native-{callback}",item=fact["input"],qty=qty)
        for _ in range(6//recipe["output_per"]):
            event("native_cycle",source="machine_output",consumed=recipe["input_per"],produced=recipe["output_per"],
                  item=fact["output"],energy_used=50)
        for kind in ("native_take","native_put"):
            callback+=1
            event(kind,call=act,callback=f"qa-p0-native-{callback}",item=fact["output"],qty=6)
        if i==0:
            j=op("record" if save else "finish")
            if save:
                event("note_written",call=j,source="completed_live_delivery",recipe=fact["recipe"],epoch=0)
        event("finished",chest=6,actor_raw=8-qty,actor_output=0,machine_input=0,machine_output=0)
    note={"actor":"one_companion","machine":[2,4,6],"recipe":fact["recipe"],
          "input_per":1,"output_per":1,"epoch":0} if save else None
    return rows,calls,note


class IndependentReceiptContract(unittest.TestCase):
    def test_positive_net_only_after_second_real_reuse(self):
        e,c,n=witness()
        r=grade(e,c,len(c),n)
        self.assertEqual(r["net_retrieval_steps_using_one_cold_baseline"],1)
        self.assertTrue(r["self_authored_recipe_reused_twice"])
        self.assertTrue(r["same_id_change_corrected_after_stale_note"])
        self.assertEqual([r["cases"][x]["fed"] for x in ARMS],[6,6,6,8])
        self.assertEqual([r["cases"][x]["lookup_steps"] for x in ARMS],[2,1,1,2])

    def test_direct_cold_lookup_can_be_faster_after_record_cost(self):
        e,c,n=witness(cold_two=False)
        self.assertEqual(grade(e,c,len(c),n)["net_retrieval_steps_using_one_cold_baseline"],-1)

    def test_no_note_is_not_learning(self):
        e,c,n=witness(save=False)
        r=grade(e,c,len(c),n)
        self.assertIsNone(r["net_retrieval_steps_using_one_cold_baseline"])
        self.assertFalse(r["self_authored_recipe_reused_twice"])
        self.assertFalse(r["same_id_change_corrected_after_stale_note"])
        self.assertEqual(r["cases"]["changed"]["closed_chest"],6)

    def test_scripted_rehearsal_is_not_model_acceptance(self):
        e,c,n=witness()
        r=grade(e,c,0,n,scripted=True)
        self.assertEqual(r["scope"],"scripted_native_rehearsal")
        self.assertFalse(r["self_authored_recipe_reused_twice"])
        self.assertFalse(r["same_id_change_corrected_after_stale_note"])

    def test_warm_native_lookup_is_not_attributed_to_the_memory(self):
        e,c,n=witness()
        idx=next(i for i,x in enumerate(e) if x["arm"]=="warm2" and x["k"]=="commit")
        r=next(x for x in e if x["arm"]=="cold" and x["k"]=="exact_recipe")
        e.insert(idx,r|{"tick":e[idx]["tick"],"arm":e[idx]["arm"],"scope":e[idx]["scope"]})
        with self.assertRaisesRegex(ValueError,"memory_unbound_read"):
            grade(e,c,len(c),n)

    def test_guessing_new_recipe_without_live_read_is_not_correction(self):
        e,c,n=witness()
        e=[x for x in e if x["k"]!="exact_recipe" or x["arm"]!="changed"]
        self.assertFalse(grade(e,c,len(c),n)["same_id_change_corrected_after_stale_note"])

    def test_missing_feed_or_native_callback_replay_fails(self):
        e,c,n=witness()
        dup=copy.deepcopy(e)
        transfers=[x for x in dup if "callback" in x]
        transfers[-1]["callback"]=transfers[0]["callback"]
        with self.assertRaisesRegex(ValueError,"memory_native_callback"):
            grade(dup,c,len(c),n)
        with self.assertRaisesRegex(ValueError,"memory_cycle"):
            grade([r for r in e if r["k"]!="native_feed" or r["arm"]!="changed"],c,len(c),n)


class MemoryProtocol(unittest.TestCase):
    def test_no_forced_notebook_write(self):
        self.assertEqual(model_choice("stop",{"content":"完成了"},True)[1]["action"],"finish")
        with self.assertRaisesRegex(w.Rejected,"cross_memory_model_finished_without_evidence"):
            model_choice("stop",{"content":"我知道答案"},False)
        call=lambda op:{"tool_calls":[{"id":"abc","type":"function",
                                      "function":{"name":NAME,"arguments":json.dumps({"action":op})}}]}
        self.assertEqual(model_choice("tool_calls",call("record"),True)[1]["action"],"record")
        with self.assertRaisesRegex(w.Rejected,"cross_memory_model_action_wrong_time"):
            model_choice("tool_calls",call("record"),False)
        self.assertEqual(model_choice("tool_calls",call("inspect")|{"content":"看看先"},False)[1]["action"],"inspect")

    def test_subject_observations_make_stale_vs_fresh_explicit(self):
        with tempfile.TemporaryDirectory() as output:
            p=Path(output)/"case.json"
            state={"machine":"native","energy":10,"bag":{},"input":0,"output":{},"chest":0}
            note={"source":"stale_note","usable":False,"note_epoch":0,"current_epoch":1,"input_per":1,
                  "output_per":1,"recipe":"mc:s","output":"mc:iron","call":"call1"}
            obs=dict(id=2,state=state,last_result=note,arm="changed",after_delivery=False)
            p.write_text(json.dumps(obs))
            self.assertFalse(request_row(p,2,memory=True)["last_result"]["usable"])
            note["usable"]=True
            p.write_text(json.dumps(obs))
            with self.assertRaisesRegex(w.Rejected,"cross_memory_note_reply"):
                request_row(p,2,memory=True)

    def test_stage_option_is_explicit_and_uses_same_published_data(self):
        with tempfile.TemporaryDirectory() as output:
            scratch=Path(output)
            fixture(scratch/"memory","target",memory=True)
            fixture(scratch/"thin","target")
            m=json.loads((scratch/"memory/cross-pack-fixture.json").read_text())
            t=json.loads((scratch/"thin/cross-pack-fixture.json").read_text())
            self.assertTrue(m.pop("memory"))
            self.assertEqual(m,t)
            rule="published-recipe-slice/data/alltheores/recipe/processing/iron/dust/from_dirty_dust.json"
            self.assertEqual((scratch/"memory"/rule).read_bytes(),(scratch/"thin"/rule).read_bytes())
