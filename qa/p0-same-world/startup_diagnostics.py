"""Fixed-schema startup diagnosis; nothing from a third-party log is copied to job output."""
import json
import os
from pathlib import Path
import re
import shlex
import stat


PHASES = ("namespace_game_ready","display_supervisor_started","xvfb_child_entered","java21_responsive","java25_responsive",
          "hmc_exec_requested", "witness_loaded","client_title","open_world","same_body_and_save",
          "delivery_order_bound","save_written")
PROBES = ("java21_probe_failed","java25_probe_failed")
DISPLAY_FAILURES = ("xvfb_spawn_failed","xvfb_exited_before_ready","xvfb_ready_timeout","xvfb_probe_timeout")
NATIVE_PATH = ("native_dirs_in_private_hmc","native_dirs_other_or_missing")
WARNINGS = {
    "xvfb_auth": re.compile(r"xauth command not found|xauth:.*(?:failed|error|timeout|cannot|unable)",re.I),
    "x11_display": re.compile(r"xvfb failed to start|(?:cannot|can't|unable to) open display|GLFW error 65550",re.I),
    "native_elf_mapping": re.compile(r"failed to map segment from shared object|ELF load command.*(?:denied|aligned)",re.I),
    "native_linkage": re.compile(r"UnsatisfiedLinkError|failed to find any of the following libraries|failed to load native",re.I),
    "java_selection": re.compile(r"(?:could not find|failed to find|no compatible|unable to locate|installing) (?:a )?java(?: runtime| version| [0-9]{1,2})",re.I),
    "unreachable_network": re.compile(r"UnknownHostException|Network is unreachable|Temporary failure in name resolution",re.I),
    "unsupported_java_class": re.compile(r"UnsupportedClassVersionError",re.I),
    "client_crash": re.compile(r"game crashed|Crash report saved to|Uncaught exception in thread|Could not initialize class",re.I),
}
TOKEN=re.compile(r"(?:^|\s)(P0_LAUNCH|P0_HOST) ([A-Za-z_0-9]+)$")
SESSION={"normal","adapter_failed","timed_out","interrupted","residual_after_exit","session_unverified"}
WINDOW=256*1024


def xvfb_child(path, command):
    """Runs only after xvfb-run has invoked its child, preserving its DISPLAY and XAUTHORITY."""
    assert list(command[:2])==["/jdk25/bin/java","-Dhmc.xvfb.check=true"]
    path.write_text("#!/bin/bash\nset -eu\n"
                    "printf '%s\\n' 'P0_LAUNCH xvfb_child_entered'\n"
                    "if ! /jdk21/bin/java -version >/dev/null 2>&1; then printf '%s\\n' 'P0_LAUNCH java21_probe_failed'; exit 61; fi\n"
                    "printf '%s\\n' 'P0_LAUNCH java21_responsive'\n"
                    "if ! /jdk25/bin/java -version >/dev/null 2>&1; then printf '%s\\n' 'P0_LAUNCH java25_probe_failed'; exit 62; fi\n"
                    "printf '%s\\n' 'P0_LAUNCH java25_responsive' 'P0_LAUNCH hmc_exec_requested'\n"
                    "exec "+shlex.join(map(str,command))+"\n")


def bounded_log(path, *, root=None):
    # All parent components are walked relative to the trustworthy staging root.
    # The game may replace logs/ with a symlink, not just the final filename.
    root=path.parent if root is None else root
    directory=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
    d=None
    try:
        parts=path.relative_to(root).parts
        if not parts or ".." in parts:
            return ""
        d=os.open(root,directory)
        for part in parts[:-1]:
            current=os.open(part,directory,dir_fd=d)
            os.close(d)
            d=current
        fd=os.open(parts[-1],os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=d)
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
                return ""
            raw=f.read(WINDOW)
            if st.st_size>WINDOW:
                f.seek(max(WINDOW,st.st_size-WINDOW))
                raw+=b"\n"+f.read(WINDOW)
        return raw.decode("utf-8","replace")
    except (OSError,ValueError):
        return ""
    finally:
        if d is not None:
            os.close(d)


def as_count(value,bound):
    return value if type(value) is int and 0<=value<=bound else None


def report(log_paths,*,session,actual_isolation,model_attempts,model_accepted,world_calls,save_verified,root=None,external_canary=None):
    phases=set()
    probes=set()
    native_path=set()
    display_failures=set()
    warnings=set()
    for path in log_paths:
        data=bounded_log(path,root=root)
        for line in data.splitlines():
            token=TOKEN.search(line)
            if token:
                channel,value=token.groups()
                if value in PHASES and ((channel=="P0_HOST")== (value in PHASES[-4:])):
                    phases.add(value)
                if channel=="P0_LAUNCH" and value in PROBES:
                    probes.add(value)
                if channel=="P0_LAUNCH" and value in DISPLAY_FAILURES:
                    display_failures.add(value)
                if channel=="P0_LAUNCH" and value in NATIVE_PATH:
                    native_path.add(value)
        warnings.update(label for label,pattern in WARNINGS.items() if pattern.search(data))
    return {"client_session":session if session in SESSION else "unknown",
            "actual_isolation":actual_isolation is True,
            "external_canary_present":external_canary if type(external_canary) is bool else None,
            "phases":[x for x in PHASES if x in phases],
            "display_startup_failure":[x for x in DISPLAY_FAILURES if x in display_failures],
            "java_probe_failure":[x for x in PROBES if x in probes],
            "native_dirs_in_private_hmc": True if native_path=={NATIVE_PATH[0]} else
                                          False if native_path=={NATIVE_PATH[1]} else None,
            "runtime_error_signals":sorted(warnings),
            "model_http_attempts":as_count(model_attempts,7),
            "accepted_model_tool_decisions":as_count(model_accepted,6),
            "completed_world_tool_receipts":as_count(world_calls,6),
            "independent_saved_world_verified":save_verified is True}


GAME_STAGES=frozenset(("HOST_SETUP","HANDOFF","INITIAL_WAIT","WAIT_INHERITED","TAKE_INHERITED",
                       "DEPOSIT_INHERITED","FEED_FRESH","WAIT_FRESH","TAKE_FRESH","DEPOSIT_FRESH","FINAL_COUNT",
                       "STAGE","STALL","PROBE_OR_DECIDE","AWAIT_ACTION","COMPLETE"))
MOVES=("TAKE_READY","DEPOSIT","FEED_FRESH","TAKE_READY","DEPOSIT")
GAME_ASSERTIONS=frozenset(("model_feed_not_authorized","model_decision_deadline","model_wrong_action",
                           "no_supported_next_action","world_receipt_rejected","fresh_feed_readback_precondition",
                           "fresh_input_not_observed","take_readback_mismatch","put_readback_mismatch",
                           "machine_batch_order","final_box_readback","fixture_deadline","native_action_deadline",
                           "fixture_unexpected_action","unexpected_failure"))
ORDER=("start","take","put","feed","take","put")


def game_failure(root,path):
    try:
        raw=bounded_log(path,root=root)
        if not 1<=len(raw)<=4096:
            return None
        row=json.loads(raw)
        if (type(row) is not dict or set(row)!={"side","stage","assertion","requested_action","verified_actions",
                                              "chest_total","companion_stock"}
                or row["side"] not in {"client","server"} or row["stage"] not in GAME_STAGES
                or row["assertion"] not in GAME_ASSERTIONS
                or row["requested_action"] not in {*MOVES,"NONE"}
                or (row["requested_action"]=="NONE")!=(row["stage"]!="AWAIT_ACTION")
                or type(row["verified_actions"]) is not list or list(MOVES[:len(row["verified_actions"])])!=row["verified_actions"]
                or any(type(row[k]) is not int or not -1<=row[k]<=256 for k in ("chest_total","companion_stock"))):
            return None
        return row
    except (ValueError,TypeError,RecursionError):
        return None


def ordered_summary(rows,kind):
    wanted = {"blocked","completed","fed","taken"}
    safe=[]
    for row,action in zip(rows,ORDER):
        if type(row) is not dict or row.get("action")!=action:
            break
        if kind=="model":
            safe.append(action)
            continue
        raw=row.get("world_receipt")
        if type(raw) is not dict:
            break
        if action=="start":
            number=as_count(raw.get("accepted_balance"),256)
            if number is None:break
            safe.append({"action":action,"chest_total_on_accept":number})
            continue
        state=raw.get("native_state")
        number=as_count(raw.get("native_quantity"),256)
        if type(state) is not str or state not in wanted or number is None:
            break
        safe.append({"action":action,"native_state":state,"native_quantity":number})
    return safe


def emit_summary(summary):
    print("P0_STARTUP "+json.dumps(summary,sort_keys=True,separators=(",",":")),flush=True)
