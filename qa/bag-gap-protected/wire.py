"""Typed files only. This module never reads credentials and has no network client."""
import hashlib
import json
import os
import re

VERSION = "craftai/bag-gap-handoff/v1"
MODE = "protected-primary-v1"
REPO = "rjs2333/CraftAI-Test-Lab"
TOOL = "workshop.bag.gap"
PROVIDER_TOOL = "workshop_bag_gap"
ITEM = "minecraft:iron_ingot"
TARGET = 32
LIMIT = 4096


class Rejected(Exception):
    """Pass a fixed, non-sensitive code only."""


def need(ok, code="invalid_binding"):
    if not ok:
        raise Rejected(code)


def fields(obj, *names):
    need(type(obj) is dict and obj.keys() == set(names), "invalid_shape")


def integer(x, low, high):
    return type(x) is int and low <= x <= high


def scope(run, attempt, repo, commit):
    need(type(run) is str and re.fullmatch(r"[1-9][0-9]{0,19}", run)
         and attempt == "1" and repo == REPO and type(commit) is str
         and re.fullmatch(r"[0-9a-f]{40}", commit), "wrong_workflow")
    return {"run": run, "attempt": 1, "repo": repo, "commit": commit}


def obj_pairs(entries):
    obj = dict(entries)
    need(len(obj) == len(entries), "duplicate_field")
    return obj


def parse(raw):
    try:
        return json.loads(raw, object_pairs_hook=obj_pairs)
    except (ValueError, UnicodeError, RecursionError):
        raise Rejected("invalid_json") from None


def canonical(obj):
    return (json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(s):
    need(type(s) is str and re.fullmatch(r"[0-9a-f]{64}", s), "invalid_hash")
    return s


def bounded(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        raw = f.read(LIMIT + 1)
    need(0 < len(raw) <= LIMIT, "file_size")
    return raw


def load(path, expected):
    raw = bounded(path)
    need(sha(raw) == digest(expected), "hash_mismatch")
    obj = parse(raw)
    need(canonical(obj) == raw, "noncanonical_artifact")
    return obj


def save(path, payload):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())


def envelope(kind, s):
    return {"version": VERSION, "mode": MODE, "kind": kind, "scope": s}


def common(obj, kind, s, *rest):
    fields(obj, "version", "mode", "kind", "scope", *rest)
    fields(obj["scope"], "run", "attempt", "repo", "commit")
    need(type(obj["scope"]["attempt"]) is int and obj["scope"] == s, "scope_mismatch")
    need(obj["version"] == VERSION and obj["mode"] == MODE and obj["kind"] == kind, "wrong_artifact")


def local_call(s):
    # Only trusted platform/run metadata and constants, never anything from an external reply.
    return {"id":"call_craftai_" + s["run"], "tool":TOOL,
            "arguments":{"item":ITEM, "target":TARGET}}


def normalized_call(call, s):
    fields(call, "id", "tool", "arguments")
    fields(call["arguments"], "item", "target")
    need(call["id"] == local_call(s)["id"] and call["tool"] == TOOL
         and call["arguments"]["item"] == ITEM and integer(call["arguments"]["target"], TARGET, TARGET),
         "tool_not_allowlisted")
    return call


def first_artifact(s, call):
    return envelope("tool-call", s) | {"backend":"primary", "attempted_requests":1,
                                      "call":normalized_call(call,s)}


def tool(obj, s):
    common(obj, "tool-call", s, "backend", "attempted_requests", "call")
    need(obj["backend"] == "primary" and integer(obj["attempted_requests"], 1, 1), "wrong_route")
    return normalized_call(obj["call"],s)


def observed_counts(x):
    fields(x, "status", "quantity", "target")
    need(x["status"] == "observed" and integer(x["quantity"], 7, 24)
         and integer(x["target"], TARGET, TARGET), "unknown_or_unverified_count")
    return x


def native_counts(x):
    fields(x, "status", "quantity", "target", "shortfall")
    counts = observed_counts({name:x[name] for name in ("status", "quantity", "target")})
    need(integer(x["shortfall"], 8, 25) and counts["target"] - counts["quantity"] == x["shortfall"],
         "inconsistent_native_shortfall")
    return counts


def pack_game(s, call, tool_sha, report):
    fields(report, "result", "neoforge", "game_source", "call_id", "tool_sha256", "workflow_run",
           "observation", "actual_tool_calls", "real_model_calls", "local_followup_answer",
           "verified_native_save", "receipt_sha256")
    need(report["result"] == "pass" and report["neoforge"] == "21.1.267"
         and report["game_source"] == "verified-keyless-native-.267"
         and report["call_id"] == call["id"] and report["workflow_run"] == s["run"]
         and digest(report["tool_sha256"]) == tool_sha
         and integer(report["actual_tool_calls"], 1, 1) and integer(report["real_model_calls"], 0, 0)
         and report["local_followup_answer"] is False and report["verified_native_save"] is True,
         "unverified_native_report")
    return envelope("native-game-receipt", s) | {
        "game_source": "verified-keyless-native-.267", "call_id":call["id"], "tool_sha256":tool_sha,
        "native_receipt_sha256":digest(report["receipt_sha256"]),
        "observation":native_counts(report["observation"]),
    }


def receipt(obj, s, call, tool_sha):
    common(obj, "native-game-receipt", s, "game_source", "call_id", "tool_sha256",
           "native_receipt_sha256", "observation")
    need(obj["game_source"] == "verified-keyless-native-.267" and obj["call_id"] == call["id"]
         and digest(obj["tool_sha256"]) == tool_sha, "unbound_game_observation")
    digest(obj["native_receipt_sha256"])
    return observed_counts(obj["observation"])
