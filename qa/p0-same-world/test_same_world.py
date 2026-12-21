import importlib.util
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("same_world_score", HERE / "score.py")
SCORE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCORE)
FIXTURE = json.loads((HERE / "fixture.json").read_text())


def replay():
    # Synthetic native-like receipts for the external scorer, not a live run.
    events = []

    def put(kind, **fields):
        index = len(events)
        events.append(dict(event=kind, scope=["world-qa", "session-qa"], tick=(index + 12) * 20,
                           seq=index, **fields))

    order = {"container": "iron_dust_order", "item": "mekanism:dust_iron"}
    item = {"item": order["item"]}
    put("open")
    put("handoff", **order, count=2, in_flight=2, batch="inherited")
    put("move", **order, actor="player", before=2, after=4, source_removed=2,
        evidence="native_player_transfer")
    put("batch_ready", **item, quantity=2, batch="inherited", evidence="native_machine_delta")
    put("move", **order, actor="companion", before=4, after=6, source_removed=2,
        evidence="native_companion_transfer", batch="inherited")
    put("batch_started", **item, quantity=2, batch="fresh")
    put("batch_ready", **item, quantity=2, batch="fresh", evidence="native_machine_delta")
    put("move", **order, actor="companion", before=6, after=8, source_removed=2,
        evidence="native_companion_transfer", batch="fresh")
    put("delivery_readback", **order, count=8, evidence="native_container_readback")

    def start(spec):
        scope = dict(case=spec["id"], machine=spec["machine"])
        tick = (len(events) + 12) * 20
        put("diagnosis_start", **scope, operation=spec["operation"], powered=True,
            stalled_windows=[[tick - 8, tick - 5], [tick - 4, tick - 1]])
        return scope

    def input_check(scope, matches):
        put("probe", **scope, powered=True, probe="INPUT_RECIPE", matches=matches,
            receipt_id=str(len(events)), evidence="native_recipe_predicate")

    def output_check(scope, remaining, compatible):
        put("probe", **scope, powered=True, probe="OUTPUT_CAPACITY", remaining_space=remaining,
            compatible_stack=compatible, current_recipe_output=2,
            receipt_id=str(len(events)), evidence="native_output_capacity")

    checks = [
        lambda s: input_check(s, False),
        lambda s: (input_check(s, True), output_check(s, 0, True)),
        lambda s: output_check(s, 64, False),
        lambda s: (output_check(s, 64, True), input_check(s, False)),
    ]
    for spec, act in zip(FIXTURE["diagnoses"], checks):
        scope = start(spec)
        act(scope)
        put("diagnosis_decision", case=scope["case"], reason=spec["cause"], learning_overhead_steps=0)
    put("close", **order, saved_count=8, save_verified=True, exit_ok=True)
    return events


class SameWorldTest(unittest.TestCase):
    def test_joint_acceptance_and_cli(self):
        events = replay()
        with TemporaryDirectory() as d:
            path = Path(d) / "replay.json"
            path.write_text(json.dumps(events))
            result = subprocess.run([sys.executable, "-IB", str(HERE / "score.py"), str(path)],
                                    check=True, capture_output=True, text=True)
        report = json.loads(result.stdout)
        self.assertEqual(report["delivery"], dict(target=8, final=8, initial=2, player_added=2,
                                                  companion_deposited=4,
                                                  companion_fresh_produced_and_deposited=2))
        self.assertEqual(report["revisit_probe_saving"], 1)
        self.assertEqual(report["revisit_net_saving"], 1)
        self.assertEqual(report["diagnoses"]["revisit_counterexample"]["cause"], "INPUT_MISMATCH")

    def test_absent_learning_cost_is_not_free(self):
        events = replay()
        for e in events:
            e.pop("learning_overhead_steps", None)
        self.assertIsNone(SCORE.score(FIXTURE, events)["revisit_net_saving"])

    def test_real_learning_cost_deducted(self):
        events = replay()
        decision = next(e for e in events if e["event"] == "diagnosis_decision" and
                        e["case"] == "blocked_revisit")
        decision["learning_overhead_steps"] = 1
        self.assertEqual(SCORE.score(FIXTURE, events)["revisit_net_saving"], 0)

    def test_ready_and_player_stock_remove_need_for_new_production(self):
        fixture = deepcopy(FIXTURE)
        fixture["delivery"].update(initial_count=4, fresh_produced=0)
        events = [e for e in replay() if e.get("batch") != "fresh"]
        for e in events:
            if e["event"] == "handoff":
                e["count"] = 4
            if e["event"] == "move":
                e["before"] += 2
                e["after"] += 2

        def score(rows):
            return SCORE.score(fixture, [dict(e, seq=i) for i, e in enumerate(rows)])

        self.assertEqual(score(events)["delivery"],
                         dict(target=8, final=8, initial=4, player_added=2,
                              companion_deposited=2, companion_fresh_produced_and_deposited=0))
        put = next(i for i, e in enumerate(events) if e.get("actor") == "companion")
        with self.assertRaisesRegex(SCORE.InvalidTrace, "missing_final_delivery"):
            score(events[:put] + events[put+1:])  # Player's two only reach six.
        with self.assertRaisesRegex(SCORE.InvalidTrace, "unpaired_move"):
            score(events[:put] + [events[put]] + events[put:])
        with self.assertRaisesRegex(SCORE.InvalidTrace, "delivery_phase"):
            score(events[:-1] + [dict(events[put], tick=events[-1]["tick"])] + events[-1:])
        with self.assertRaisesRegex(SCORE.InvalidTrace, "overproduction"):
            unwanted = next(e for e in replay() if e["event"] == "batch_started")
            score(events[:put] + [dict(unwanted, tick=events[put]["tick"])] + events[put:])

    def test_negative_controls(self):
        def obj(kind, **fields):
            return lambda e: e["event"] == kind and all(e.get(k) == v for k, v in fields.items())
        changes = [
            ("mixed_world_or_session", obj("probe"), {"scope": ["other", "same-id"]}),
            ("unproven_delivery", obj("move", actor="player"), {"actor": "companion"}),
            ("unpaired_move", obj("move", batch="fresh"), {"source_removed": 1}),
            ("overproduction", obj("batch_started"), {"quantity": 4}),
            ("unproven_output", obj("batch_ready", batch="fresh"), {"evidence": "claim"}),
            ("missing_final_delivery", obj("delivery_readback"), {"count": 7}),
            ("stale_probe", obj("probe", case="blocked_revisit"), {"machine": "iron_b"}),
            ("missing_stall_windows", obj("diagnosis_start"), {"stalled_windows": [[1, 2]]}),
            ("probe_not_powered", obj("probe", case="blocked_revisit"), {"powered": False}),
            ("unproven_input_probe", obj("probe", case="changed_feed_cold"), {"matches": None}),
            ("unproven_diagnosis", obj("probe", case="blocked_revisit"), {"compatible_stack": True}),
            ("unproven_diagnosis", obj("diagnosis_decision", case="revisit_counterexample"),
             {"reason": "OUTPUT_BLOCKED"}),
            ("save_closeout", obj("close"), {"saved_count": 7}),
            ("save_closeout", obj("close"), {"save_verified": False}),
        ]
        for reason, selector, mutation in changes:
            with self.subTest(reason=reason):
                events = replay()
                next(e for e in events if selector(e)).update(mutation)
                with self.assertRaisesRegex(SCORE.InvalidTrace, reason):
                    SCORE.score(FIXTURE, events)

    def test_duplicate_receipt_fails(self):
        events = replay()
        first, second, *_ = [e for e in events if e["event"] == "probe"]
        second["receipt_id"] = first["receipt_id"]
        with self.assertRaisesRegex(SCORE.InvalidTrace, "duplicate_probe"):
            SCORE.score(FIXTURE, events)


if __name__ == "__main__":
    unittest.main()
