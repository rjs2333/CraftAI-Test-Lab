"""Game boundary: this file runs only under the proven non-privileged chroot."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

WORK = Path("/work")
NAMES = ("pid","mnt","net","ipc","uts")
GATE = WORK / "native-isolation-ok"
X_LOG = WORK / "p0-xvfb.private.log"
DISPLAY_ARGS = ("-a", "-s", "-screen 0 960x600x24 -nolisten tcp +extension GLX +render -noreset")
DISPLAY_ENV = {"HOME":"/work","PATH":"/jdk21/bin:/usr/bin:/bin","LANG":"C.UTF-8",
               "JAVA_HOME":"/jdk21","HMC_FILES_LOCATION":"/work/hmc","LIBGL_ALWAYS_SOFTWARE":"1",
               "GITHUB_ACTIONS":"true","CI":"true"}
# Xvfb invokes this fixed no-op only after its ready signal and the wrapper's
# local display/auth checks. The actual game child probes the mounted JVMs;
# no duplicate cold Java startup is needed in the no-Key eligibility check.
DISPLAY_ONLY = ("/usr/bin/true",)


def marker(name):
    print("P0_LAUNCH "+name,flush=True)


def run_display(argv, *, budget=20, post_ready_timeout=None):
    # Do not exec xvfb-run from namespace init. Xorg deliberately skips its
    # SIGUSR1 readiness notification to a PID-1 parent, so xvfb-run would wait
    # for Xvfb to exit instead of calling our client.
    with tempfile.TemporaryDirectory(prefix="p0-xvfb.",dir="/tmp") as state:
        ready=Path(state)/"ready"
        cmd=("/usr/bin/xvfb-run",*DISPLAY_ARGS,"-e",str(X_LOG),
             "/bin/bash","-ec",
             'test -n "$DISPLAY"; test -r "$XAUTHORITY"; : > "$1"; shift; exec "$@"',
             "p0-xvfb-client",str(ready),*argv)
        marker("display_supervisor_started")
        try:
            child=subprocess.Popen(cmd,cwd=WORK,env=DISPLAY_ENV,stdin=subprocess.DEVNULL)
        except OSError:
            marker("xvfb_spawn_failed")
            return 63
        try:
            deadline=time.monotonic()+budget
            while not ready.is_file():
                rc=child.poll()
                if rc is not None:
                    # A short successful probe can create its marker and exit between polls.
                    if ready.is_file():
                        return rc
                    marker("xvfb_exited_before_ready")
                    return rc if rc > 0 else 63
                if time.monotonic() >= deadline:
                    marker("xvfb_ready_timeout")
                    return 64
                time.sleep(.05)
            try:
                rc=child.wait(timeout=post_ready_timeout)
                return rc if rc >= 0 else 128-rc
            except subprocess.TimeoutExpired:
                marker("xvfb_probe_timeout")
                return 65
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            # We return to namespace PID 1; when it exits the kernel also
            # shuts down any remaining Xvfb/client descendants in this namespace.


def need(ok):
    if not ok:
        raise ValueError("p0_native_isolation")


def enter(mode, outer, foreign, canary):
    need(os.getuid()>0 and not Path(canary).exists() and
         not any(k in os.environ for k in ("APPROVED_PRIMARY_KEY","APPROVED_PRIMARY_URL","APPROVED_PRIMARY_MODEL")))
    status=Path("/proc/self/status").read_text()
    need("CapEff:\t0000000000000000" in status and "NoNewPrivs:\t1" in status)
    need(all(os.readlink("/proc/self/ns/"+kind)!=value
             for kind,value in zip(NAMES,outer.split(","),strict=True)))
    need(not Path("/proc",foreign).exists())
    need(not any(row.split()[1:2]==["00000000"] for row in Path("/proc/net/route").read_text().splitlines()[1:]))
    need(not any(Path(p).exists() for p in ("/home/runner","/github","/run/docker.sock")))
    (WORK/"native-isolation-ok").write_bytes(b"mount-pid-net-ipc-uts-chroot-nonroot-noenv\n")
    need(os.getpid()==1)
    if mode=="preflight":
        code=run_display(DISPLAY_ONLY,post_ready_timeout=4)
        if code==0:
            marker("keyless_xvfb_ready")
        return code
    launch=WORK/"launch-hmc-in-chroot.sh"
    need(mode=="game" and launch.is_file())
    marker("namespace_game_ready")
    return run_display(("/bin/bash",str(launch)))


if __name__=="__main__":
    try:
        code=enter(*sys.argv[1:])
    except Exception:
        raise SystemExit("FAIL p0_game_isolation") from None
    raise SystemExit(code)
