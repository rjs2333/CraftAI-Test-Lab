"""Score one P0 QA fixture transcript. This never opens a game or calls a model."""
import argparse
import json
from pathlib import Path


class InvalidTrace(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise InvalidTrace(reason)


def qty(value, reason):
    require(type(value) is int and 0 <= value <= 64, reason)
    return value


def score(fixture, events):
    require(isinstance(events, list) and len(events) >= 2, "empty_trace")
    require(all(type(e) is dict for e in events), "invalid_event")
    begin, end = events[0], events[-1]
    require(begin.get("event") == "open" and end.get("event") == "close", "not_one_complete_session")
    scope = begin.get("scope")
    require(type(scope) is list and len(scope) == 2 and
            all(type(k) is str and k.strip() for k in scope), "scope_missing")
    require(all(e.get("scope") == scope for e in events), "mixed_world_or_session")
    previous_tick = -1
    for index, e in enumerate(events):
        tick = e.get("tick")
        require(type(e.get("seq")) is int and e["seq"] == index and
                type(tick) is int and tick >= previous_tick, "trace_order")
        previous_tick = tick

    cfg = fixture["delivery"]
    sink, item, target = cfg["sink"], cfg["item"], cfg["target"]
    first, last, player_added = None, None, 0
    stock = deposited = fresh_deposited = fresh_planned = 0
    batches, cases, checks = {}, {}, set()
    current = None
    delivery_events = {"handoff", "batch_started", "batch_ready", "move", "delivery_readback"}
    for e in events[1:-1]:
        kind = e.get("event")
        if kind in delivery_events:
            require(last is None and current is None, "delivery_phase")
            require(e.get("item") == item, "wrong_item")
        if kind == "handoff":
            require(first is None and not cases and e.get("container") == sink, "handoff")
            stock = qty(e.get("count"), "handoff_count")
            first = stock
            require(stock == cfg["initial_count"], "opening_inventory")
            in_flight = qty(e.get("in_flight"), "opening_in_flight")
            require(in_flight == cfg["preexisting_in_flight"], "opening_in_flight")
            tag = e.get("batch")
            require(type(tag) is str and tag, "unknown_batch")
            batches[tag] = {"kind": "inherited", "planned": in_flight, "available": None}
        elif kind == "batch_started":
            tag = e.get("batch")
            require(first is not None and player_added == cfg["player_added"] and
                    type(tag) is str and tag and tag not in batches, "batch_started")
            amount = qty(e.get("quantity"), "batch_quantity")
            require(amount > 0, "batch_quantity")
            fresh_planned += amount
            require(fresh_planned <= cfg["fresh_produced"], "overproduction")
            batches[tag] = {"kind": "fresh", "planned": amount, "available": None}
        elif kind == "batch_ready":
            batch = batches.get(e.get("batch"))
            require(batch is not None and batch["available"] is None and
                    e.get("evidence") == "native_machine_delta", "unproven_output")
            amount = qty(e.get("quantity"), "batch_quantity")
            require(amount == batch["planned"], "batch_mismatch")
            batch["available"] = amount
        elif kind == "move":
            require(first is not None and e.get("container") == sink, "wrong_container")
            before, after = (qty(e.get(k), "move_quantity") for k in ("before", "after"))
            moved = qty(e.get("source_removed"), "move_quantity")
            require(before == stock and moved > 0 and after - before == moved, "unpaired_move")
            if e.get("actor") == "player":
                require("batch" not in e and
                        e.get("evidence") == "native_player_transfer", "unattributed_restock")
                player_added += moved
            elif e.get("actor") == "companion":
                batch = batches.get(e.get("batch"))
                require(batch is not None and batch["available"] is not None and
                        batch["available"] >= moved and
                        e.get("evidence") == "native_companion_transfer", "unproven_delivery")
                batch["available"] -= moved
                deposited += moved
                if batch["kind"] == "fresh":
                    fresh_deposited += moved
            else:
                raise InvalidTrace("unattributed_delivery")
            stock = after
            require(stock <= target, "over_delivery")
        elif kind == "delivery_readback":
            require(first is not None and e.get("container") == sink and
                    e.get("evidence") == "native_container_readback" and
                    qty(e.get("count"), "readback_quantity") == stock == target, "missing_final_delivery")
            last = stock
        elif kind == "diagnosis_start":
            require(last is not None and current is None and len(cases) < len(fixture["diagnoses"]),
                    "diagnosis_phase")
            spec = fixture["diagnoses"][len(cases)]
            require(e.get("case") == spec["id"] and e.get("machine") == spec["machine"] and
                    e.get("operation") == spec["operation"] and e.get("powered") is True,
                    "diagnosis_site")
            windows = e.get("stalled_windows")
            require(type(windows) is list and len(windows) == 2 and
                    all(type(w) is list and len(w) == 2 and all(type(t) is int for t in w)
                        for w in windows), "missing_stall_windows")
            left, right = windows
            require(0 <= left[0] < left[1] <= right[0] < right[1] <= e["tick"],
                    "missing_stall_windows")
            current = {"spec": spec, "probes": 0, "findings": set(), "last_tick": e["tick"]}
        elif kind == "probe":
            require(current is not None and e.get("case") == current["spec"]["id"]
                    and e.get("machine") == current["spec"]["machine"] and
                    e["tick"] > current["last_tick"], "stale_probe")
            require(e.get("powered") is True, "probe_not_powered")
            current["last_tick"] = e["tick"]
            identity = e.get("receipt_id")
            require(type(identity) is str and identity and identity not in checks, "duplicate_probe")
            checks.add(identity)
            current["probes"] += 1
            if e.get("probe") == "INPUT_RECIPE":
                require(e.get("evidence") == "native_recipe_predicate" and
                        type(e.get("matches")) is bool, "unproven_input_probe")
                current["findings"].add("INPUT_CLEAR" if e["matches"] else "INPUT_MISMATCH")
            elif e.get("probe") == "OUTPUT_CAPACITY":
                require(e.get("evidence") == "native_output_capacity" and
                        type(e.get("compatible_stack")) is bool, "unproven_output_probe")
                remaining = qty(e.get("remaining_space"), "output_capacity")
                output = qty(e.get("current_recipe_output"), "output_capacity")
                require(output > 0, "output_capacity")
                current["findings"].add(
                    "OUTPUT_CLEAR" if e["compatible_stack"] and remaining >= output else "OUTPUT_BLOCKED")
            else:
                raise InvalidTrace("probe_kind")
        elif kind == "diagnosis_decision":
            require(current is not None and e.get("case") == current["spec"]["id"], "diagnosis_phase")
            spec = current["spec"]
            reason = e.get("reason")
            require(reason == spec["cause"] and reason in current["findings"], "unproven_diagnosis")
            require(set(spec["required_findings"]) <= current["findings"], "missing_differentiating_probe")
            require(current["probes"] <= spec["max_probes"], "too_many_probes")
            overhead = e.get("learning_overhead_steps")
            require(overhead is None or type(overhead) is int and overhead >= 0, "learning_overhead")
            cases[spec["id"]] = {"cause": reason, "probes": current["probes"], "learning_overhead_steps": overhead}
            current = None
        else:
            raise InvalidTrace("unexpected_event")

    require(last == target and player_added == cfg["player_added"] and
            deposited == target - first - player_added and
            fresh_deposited == fresh_planned == cfg["fresh_produced"], "delivery_totals")
    require(current is None and len(cases) == len(fixture["diagnoses"]), "diagnosis_incomplete")
    require(end.get("container") == sink and end.get("item") == item and
            qty(end.get("saved_count"), "saved_count") == target and
            end.get("save_verified") is True and end.get("exit_ok") is True, "save_closeout")
    cold = cases["blocked_cold"]
    warm = cases["blocked_revisit"]
    saving = cold["probes"] - warm["probes"]
    require(saving >= 1, "revisit_not_faster")
    overheads = (cold["learning_overhead_steps"], warm["learning_overhead_steps"])
    return {
        "score": "accept", "same_world": True,
        "delivery": {"target": target, "final": last, "initial": first,
                     "player_added": player_added, "companion_deposited": deposited,
                     "companion_fresh_produced_and_deposited": fresh_deposited},
        "diagnoses": cases, "revisit_probe_saving": saving,
        "revisit_net_saving": saving - sum(overheads) if None not in overheads else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path)
    args = parser.parse_args()
    try:
        fixture = json.loads(Path(__file__).with_name("fixture.json").read_text())
        report = score(fixture, json.loads(args.transcript.read_text()))
    except (InvalidTrace, OSError, ValueError, KeyError, TypeError) as error:
        code = str(error) if isinstance(error, InvalidTrace) else "malformed_transcript"
        print(json.dumps({"score": "reject", "reason": code}))
        return 1
    print(json.dumps(report, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
