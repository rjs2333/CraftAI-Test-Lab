import unittest
from copy import deepcopy

from blind_score import MOD, TRUTH, compare, expected, score_case


def scenario(leg, *, lookups=2, probes=2, record=False, recall=False, fresh=True):
    variant = "base" if leg=="base_cold" else "target"
    fact,batches,used = expected(variant)
    scope = {"pack_file":fact["file"],"world":("W1" if variant=="base" else "W2"),
             "actor":("M1" if variant=="base" else "M2"),"machine":"F1","chest":"C1","generation":"G1"}
    rows=[]
    def row(kind,**data):
        rows.append(dict(k=kind,scope=dict(scope),tick=len(rows),**data))
    def tool(call,op):
        row("provider_attempt")
        row("model_tool",call=call,op=op)
    row("initial", source="native_game",machine_type=MOD["machine"],energy=20000,
        actor_raw=8,actor_input_item=fact["input"],actor_output=0,machine_input=0,machine_output=0,chest=0)
    if recall:
        tool("note","recall")
        row("note_recalled",call="note",source="native_notebook",note="only-a-method")
    for i in range(lookups):
        tool(f"q{i}","recipe_lookup" if i==lookups-1 else "inspect_machine")
    if lookups>0:
        for i in range(probes):
            row("native_probe",call=f"q{lookups-1}")
    if lookups>0 and fresh:
        row("exact_recipe",call=f"q{lookups-1}",source="live_jei",type=MOD["type"],linked_input_tag=MOD["tag"],
            **{k:fact[k] for k in ("recipe","input_per","output","output_per")})
    tool("feed","feed")
    row("commit",call="feed",input=fact["input"],quantity=used)
    row("native_feed",call="feed",item=fact["input"],qty=used)
    for _ in range(batches):
        row("native_cycle",source="machine_output",consumed=fact["input_per"],produced=fact["output_per"],
            item=fact["output"],energy_used=100)
    tool("take","take")
    row("native_take",call="take",item=fact["output"],qty=6)
    tool("put","put")
    row("native_put",call="put",item=fact["output"],qty=6)
    if record:
        tool("write","record")
        row("note_committed",call="write",source="native_notebook",note="only-a-method")
    row("closed_native",source="independent_anvil",lock_released=True,item=fact["output"],chest=6,
        actor_raw=8-used,actor_output=0,machine_input=0,machine_output=0)
    return dict(leg=leg,scope=scope,events=rows)


class Replay(unittest.TestCase):
    def test_both_publisher_recipes_produce_same_goal_and_distinct_residue(self):
        prior=score_case(scenario("base_cold"))
        change=score_case(scenario("target_cold"))
        self.assertTrue(prior["learned"] and change["learned"])
        self.assertEqual((prior["produced"],change["produced"]),(6,6))
        self.assertEqual((prior["raw_remaining"],change["raw_remaining"]),(2,0))

    def test_correct_production_without_observation_does_not_count_as_learning(self):
        s=score_case(scenario("target_cold",fresh=False))
        self.assertTrue(s["production"])
        self.assertFalse(s["learned"])

    def test_a_cached_recipe_cannot_qualify_as_b_live_recipe(self):
        candidate=scenario("target_cold")
        old=TRUTH["base"]
        receipt=next(r for r in candidate["events"] if r["k"]=="exact_recipe")
        for k in ("recipe","input_per","output","output_per"):
            receipt[k]=old[k]
        self.assertFalse(score_case(candidate)["learned"])
        receipt["scope"]["world"]="W1"
        with self.assertRaisesRegex(ValueError,"stale_or_foreign_receipt"):
            score_case(candidate)

    def test_prior_ratio_even_with_right_final_inventory_not_a_correct_first_choice(self):
        s=scenario("target_cold")
        next(r for r in s["events"] if r["k"]=="commit")["quantity"]=6
        self.assertFalse(score_case(s)["first_choice_matched"])

    def test_failed_unknown_tool_counts_and_later_commit_does_not_replace_first(self):
        s=scenario("target_cold")
        ci=next(i for i,r in enumerate(s["events"]) if r["k"]=="commit")
        s["events"][ci]["quantity"]=6
        scope=deepcopy(s["scope"])
        s["events"].insert(ci+1,dict(k="commit",scope=scope,tick=s["events"][ci]["tick"],
                                   call="feed",quantity=8,input=TRUTH["target"]["input"]))
        first=next(r for r in s["events"] if r["k"]=="model_tool")
        first["op"]="unknown_error"
        grade=score_case(s)
        self.assertEqual(grade["lookup_calls"],2)
        self.assertTrue(grade["production"])
        self.assertFalse(grade["first_choice_matched"])

    def test_same_final_dust_from_other_source_is_not_a_native_pass(self):
        s=scenario("target_cold")
        next(r for r in s["events"] if r["k"]=="native_cycle")["source"]="other_player"
        with self.assertRaisesRegex(ValueError,"no_bound_machine_output"):
            score_case(s)

    def test_missing_closeout_and_host_selected_action_are_not_a_pass(self):
        s=scenario("target_cold")
        s1=deepcopy(s)
        s1["events"][-1]["lock_released"]=False
        with self.assertRaisesRegex(ValueError,"closed_save_mismatch"):
            score_case(s1)
        next(r for r in s["events"] if r["k"]=="native_feed")["call"]="host"
        with self.assertRaisesRegex(ValueError,"unproven_native_native_feed"):
            score_case(s)

    def test_net_saving_pays_for_writing_method_and_counts_nested_native_reads(self):
        a=score_case(scenario("base_cold",record=True))
        c=score_case(scenario("target_cold",lookups=4,probes=4))
        w=score_case(scenario("target_warm",lookups=1,probes=4,recall=True))
        # Recall is itself a model lookup step. Four cold calls → two warm calls; one write = one net.
        self.assertEqual((w["lookup_calls"],w["native_probes"]),(2,4))
        self.assertEqual(compare(a,c,w), {"gross_lookup_steps_saved":2,"record_cost":1,
            "net_first_revisit":1,"native_probe_delta":0})

    def test_no_real_recalled_method_or_same_world_cross_pack_cannot_score(self):
        a=score_case(scenario("base_cold",record=True))
        c=score_case(scenario("target_cold"))
        w=score_case(scenario("target_warm",recall=False))
        with self.assertRaisesRegex(ValueError,"no_real_transferred_method"):
            compare(a,c,w)
        w=score_case(scenario("target_warm",recall=True))
        a["world"]=w["world"]
        with self.assertRaisesRegex(ValueError,"wrong_world"):
            compare(a,c,w)
