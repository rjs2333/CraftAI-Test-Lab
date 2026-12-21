"""Evaluator for trusted host receipts. Standalone tests are offline, never certify a live run."""
import json
from pathlib import Path

TRUTH = json.loads((Path(__file__).parent/"recipe-facts.json").read_text())
MOD = TRUTH["shared"]
MACHINE_OUTPUT = "machine_output"
SCOPE_KEYS = {"pack_file", "world", "actor", "machine", "chest", "generation"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def number(value):
    return type(value) is int and value >= 0


def expected(variant):
    fact = TRUTH[variant]
    batch, rem = divmod(MOD["target"], fact["output_per"])
    require(not rem, "non_exact_fixture_target")
    used = batch * fact["input_per"]
    require(MOD["initial_raw"] >= used, "non_exact_fixture_supply")
    return fact, batch, used


def score_case(run):
    variant = {"base_cold":"base", "target_cold":"target", "target_warm":"target"}[run["leg"]]
    fact, batch_no, used = expected(variant)
    scope = run["scope"]
    require(set(scope) == SCOPE_KEYS and scope["pack_file"] == fact["file"]
            and all(type(scope[k]) is str and scope[k] for k in SCOPE_KEYS-{"pack_file"}), "bad_scope")
    trace = run["events"]
    require(type(trace) is list and len(trace) > 1, "missing_trace")
    for position, ev in enumerate(trace):
        require(ev["scope"] == scope and number(ev["tick"]) and (position==0 or ev["tick"] >= trace[position-1]["tick"]),
                "stale_or_foreign_receipt")
    calls = {}
    for i, row in enumerate(trace):
        if row["k"] == "model_tool":
            require(type(row["call"]) is str and row["call"] and row["call"] not in calls, "tool_call_reused")
            calls[row["call"]] = i
    def model_before(i, row):
        return row.get("call") in calls and calls[row["call"]] < i
    def select(kind):
        return [(i, row) for i,row in enumerate(trace) if row["k"] == kind]
    def once(kind):
        rows = select(kind)
        require(len(rows)==1, "missing_or_repeated_"+kind)
        return rows[0]

    si, start = once("initial")
    require(si==0 and start.get("source")=="native_game" and start.get("machine_type")==MOD["machine"]
            and start.get("actor_raw")==MOD["initial_raw"] and start.get("actor_input_item")==fact["input"]
            and start.get("actor_output")==0 and start.get("machine_input")==0 and start.get("machine_output")==0
            and start.get("chest")==0 and number(start.get("energy")) and start["energy"]>0, "dirty_baseline")

    decisions = select("commit")
    require(bool(decisions), "no_model_choice")
    ci, choice = decisions[0]
    require(ci>si and all(model_before(i,row) for i,row in decisions), "no_model_choice")
    wanted = {k:fact[k] for k in ("recipe", "input_per", "output", "output_per")}
    observed = list((i,e) for i,e in select("exact_recipe")
                    if si < i < ci and model_before(i,e) and e.get("source") in ("pack_lens", "live_jei", "live_recipe_manager")
                    and e.get("type") == MOD["type"] and e.get("linked_input_tag") == MOD["tag"]
                    and all(e.get(k)==v and type(e.get(k)) is type(v) for k,v in wanted.items()))
    adopted = choice.get("input")==fact["input"] and type(choice.get("quantity")) is int and choice["quantity"]==used
    learned = bool(observed) and adopted

    def actual(kind, item, qty):
        rows = select(kind)
        require(bool(rows), "missing_native_"+kind)
        require(all(ci < i and model_before(i,row) and row.get("item")==item and number(row.get("qty")) and row["qty"]>0
                    for i,row in rows), "unproven_native_"+kind)
        require(sum(row["qty"] for _,row in rows)==qty, "wrong_total_"+kind)
        return rows
    feeds = actual("native_feed", fact["input"], used)
    takes = actual("native_take", fact["output"], MOD["target"])
    puts = actual("native_put", fact["output"], MOD["target"])
    cycles = select("native_cycle")
    require(len(cycles)==batch_no and all(cycles[j][1]["tick"]>cycles[j-1][1]["tick"] for j in range(1,len(cycles))),
            "wrong_native_cycle_count")

    fed = made = taken = deposited = cycles_seen = 0
    for position, row in enumerate(trace):
        k = row["k"]
        if k == "native_feed":
            fed += row["qty"]
        elif k == "native_cycle":
            require(position>ci and row.get("source")==MACHINE_OUTPUT
                    and row.get("consumed")==fact["input_per"] and row.get("produced")==fact["output_per"]
                    and row.get("item")==fact["output"] and number(row.get("energy_used")) and row["energy_used"]>0,
                    "no_bound_machine_output")
            cycles_seen += 1
            made += row["produced"]
            require(fed >= cycles_seen * fact["input_per"], "unfed_machine_output")
        elif k=="native_take":
            taken += row["qty"]
            require(taken <= made, "take_precedes_machine_output")
        elif k=="native_put":
            deposited += row["qty"]
            require(deposited <= taken, "delivery_not_from_machine")

    fi, closed = once("closed_native")
    require(fi==len(trace)-1 and fi>max(feeds[-1][0],takes[-1][0],puts[-1][0])
            and closed.get("source")=="independent_anvil" and closed.get("lock_released") is True
            and closed.get("item")==fact["output"] and closed.get("chest") == 6
            and closed.get("actor_raw")==MOD["initial_raw"]-used
            and closed.get("actor_output")==0 and closed.get("machine_input")==0 and closed.get("machine_output")==0,
            "closed_save_mismatch")

    # Count all model-tool attempts before the first commit, even errors and unknown tool names.
    # Its own submission call is not a query, and recording is accounted for separately.
    lookup = [e for i,e in select("model_tool")
              if i<ci and e["op"]!="record" and e["call"]!=choice["call"]]
    native_probes = [e for i,e in select("native_probe") if i<ci and model_before(i,e)]
    authoring_calls = [e["call"] for _,e in select("model_tool") if e["op"] == "record"]
    real_notes = {e["note"]: e["call"] for i,e in select("note_committed")
                  if model_before(i,e) and e.get("call") in authoring_calls and e.get("source")=="native_notebook"}
    notes_used = {e["note"] for i,e in select("note_recalled")
                  if i<ci and model_before(i,e) and trace[calls[e["call"]]]["op"]=="recall"
                  and e.get("source")=="native_notebook"}
    return {"leg":run["leg"], "world":scope["world"], "generation":scope["generation"],
            "learned":learned, "production":True, "first_choice_matched":adopted,
            "lookup_calls":len(lookup), "native_probes":len(native_probes), "all_tool_calls":len(calls),
            "model_http_attempts":len(select("provider_attempt")), "recording_calls":len(authoring_calls),
            "notes_written":sorted(real_notes), "notes_recalled":sorted(notes_used),
            "produced":MOD["target"], "raw_remaining":MOD["initial_raw"]-used}


def compare(base, cold, warm):
    require([r["leg"] for r in (base,cold,warm)]==["base_cold","target_cold","target_warm"], "wrong_pair")
    require(base["world"] != cold["world"] == warm["world"]
            and cold["generation"]==warm["generation"], "target_pair_wrong_world_or_generation")
    require(all(r["production"] and r["learned"] for r in (base,cold,warm)), "not_comparable")
    require(not cold["notes_recalled"] and bool(set(warm["notes_recalled"]) & set(base["notes_written"])),
            "no_real_transferred_method")
    gross = cold["lookup_calls"]-warm["lookup_calls"]
    return {"gross_lookup_steps_saved":gross,
            "record_cost":base["recording_calls"],
            "net_first_revisit":gross-base["recording_calls"],
            "native_probe_delta":cold["native_probes"]-warm["native_probes"]}
