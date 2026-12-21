"""Game boundary: this file runs only under the proven non-privileged chroot."""
import os
from pathlib import Path
import subprocess
import sys

WORK = Path("/work")
NAMES = ("pid","mnt","net","ipc","uts")
GATE = WORK / "native-isolation-ok"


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
    if mode=="preflight":
        # Probe the same display client and both JVM launchers without a Minecraft process.
        # Passing only the earlier mount/proc checks did not exercise the actual Xvfb child.
        cmd=("/usr/bin/xvfb-run","-a","-s","-screen 0 960x600x24 +extension GLX +render -noreset",
             "/bin/bash","-ec",'test -n "$DISPLAY"; /jdk21/bin/java -version >/dev/null 2>&1; /jdk25/bin/java -version >/dev/null 2>&1')
        subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       timeout=20,check=True)
        print("P0_LAUNCH keyless_xvfb_jdks_ready",flush=True)
        return
    need(mode=="game" and (WORK/"launch-in-chroot.sh").is_file())
    print("P0_LAUNCH namespace_game_ready",flush=True)
    os.chdir(WORK)
    os.execve("/bin/bash",["bash","/work/launch-in-chroot.sh"],os.environ)


if __name__=="__main__":
    try:
        enter(*sys.argv[1:])
    except Exception:
        raise SystemExit("FAIL p0_game_isolation") from None
