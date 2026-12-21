"""Prepare only the fresh run directory for the isolated keyless Minecraft subprocess."""
from dataclasses import dataclass
from pathlib import Path
import os
import shlex
import shutil
import stat
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
NAMES = ("pid","mnt","net","ipc","uts")
PROOF = b"mount-pid-net-ipc-uts-chroot-nonroot-noenv\n"
CLEAN = {"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C.UTF-8"}


@dataclass(frozen=True)
class ExternalCanary:
    path: Path
    device: int
    inode: int


CANARY = b"p0-outside-chroot"


def external_canary(parent):
    fd, name = tempfile.mkstemp(prefix="p0-external-canary.", dir=parent)
    with os.fdopen(fd, "wb") as marker:
        marker.write(CANARY)
        marker.flush()
        seen = os.fstat(marker.fileno())
    return ExternalCanary(Path(name), seen.st_dev, seen.st_ino)


def alive(canary, parent):
    try:
        seen = canary.path.stat(follow_symlinks=False)
    except (AttributeError, OSError):
        return False
    return (canary.path.is_absolute() and canary.path.parent == parent
            and stat.S_ISREG(seen.st_mode) and seen.st_uid == os.getuid()
            and stat.S_IMODE(seen.st_mode) == 0o600 and seen.st_nlink == 1
            and seen.st_size == len(CANARY) and (seen.st_dev, seen.st_ino) == (canary.device, canary.inode))


def release(canary, parent):
    if alive(canary, parent):
        canary.path.unlink()


def envelope(args_file, home, j21, j25, *, mode, canary):
    if not alive(canary, home.parent):
        raise ValueError("p0_external_canary_missing")
    root = home / "isolated-root"
    root.mkdir(mode=0o700)
    for path in ("usr","proc","dev","dev/shm","etc","etc/fonts","tmp","work","jdk21","jdk25"):
        (root/path).mkdir()
    for name in ("null","zero","urandom"):
        (root/"dev"/name).touch()
    for name in ("bin","sbin","lib","lib64"):
        (root/name).symlink_to("usr/"+name)
    shutil.copyfile(HERE/"real_model_inside.py",home/"isolated-entry.py")
    outside=",".join(os.readlink("/proc/self/ns/"+kind) for kind in NAMES)
    # Compare PID to the actual host, and pass the path to a canary kept live
    # outside the mounted /work by the supervisor until the process is closed.
    pid=str(os.getpid())
    invoke=["/usr/bin/sudo","-n","/usr/bin/unshare","--mount","--pid","--net","--ipc","--uts","--fork",
            "--kill-child","/usr/bin/bash",str(HERE/"real_model_namespace.sh"),
            str(root),str(home),str(j21.resolve().parent.parent),str(j25.resolve().parent.parent),
            str(os.getuid()),str(os.getgid()),mode,outside,pid,str(canary.path)]
    args_file.write_text("#!/usr/bin/env bash\nexec "+shlex.join(map(str,invoke))+"\n")
    args_file.chmod(0o700)
    if mode=="preflight":
        subprocess.run([str(args_file)],env=CLEAN,stdin=subprocess.DEVNULL,check=True,timeout=30)
        if not proved(home) or not alive(canary, home.parent):
            raise ValueError("p0_isolation_proof_missing")
    return args_file


def proved(home):
    path=home/"native-isolation-ok"
    return path.is_file() and not path.is_symlink() and path.stat().st_size==len(PROOF) and path.read_bytes()==PROOF


def preflight(tmp,j21,j25):
    with tempfile.TemporaryDirectory(prefix="craftai-p0-model-preflight.",dir=tmp) as directory:
        home=Path(directory).resolve()
        canary=external_canary(home.parent)
        try:
            envelope(home/"keyless-launch.sh",home,j21,j25,mode="preflight",canary=canary)
        finally:
            release(canary,home.parent)
