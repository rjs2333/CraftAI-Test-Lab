#!/usr/bin/env python3
"""Bounded ATM10 8.7 dedicated-server smoke; publishes allowlisted facts only."""
import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import pwd
import re
import resource
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import zipfile

GiB = 1024**3
VERSION = "21.1.268"
SERVER_URL = "https://mediafilez.forgecdn.net/files/10130/202/ServerFiles-8.7.zip"
SERVER_BYTES = 1265038402
SERVER_SHA = "328782f79b5d7c98bf7b80954f4d6f5be5539a8172c305c5de536d2fe01b9960"
INSTALLER = f"neoforge-{VERSION}-installer.jar"
INSTALLER_SHA = "6e9da1f350ab34b303ebdec2d446389bd176632d84b61f7ba52eb5a80086c8ff"
WORLD = "atm10-ci-world"
PORT = 25565
RESERVE = 3 * GiB
DONE = re.compile(rb"\bDone \([0-9]+(?:\.[0-9]+)?s\)! For help, type")
SCORE = re.compile(rb"persist_atm10 has 87 (?:\[atmcitest\]|atmcitest)(?:\r?\n|$)")
SAVED = re.compile(rb"ThreadedAnvilChunkStorage: All dimensions are saved")
# Trusted literal stages only; raw process output never reaches public Actions stdout/artifacts.
STAGES = {
    "archive", "installer", "preflight", "boot1", "boot2", "done1", "done2", "saved1",
    "saved2", "persisted", "success", "audit",
}
def report(stage, **measurements):
    assert stage in STAGES
    assert all(isinstance(x, int) for x in measurements.values())
    s = f"ATM10 8.7 dedicated server: {stage}" + "".join(f"; {k}={v}" for k,v in measurements.items())
    print(s, flush=True)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as f:
            f.write(f"- {s}\n")

class Blocked(Exception):
    pass

def require(ok, code):
    if not ok:
        raise Blocked(code)

def download(url, path, max_bytes, expected, cwd, log):
    require(url == SERVER_URL, "UNAPPROVED_DOWNLOAD_URL")
    with log.open("ab") as f:
        rv = subprocess.run(["curl", "-fsS", "--proto", "=https", "--max-time", "600",
            "--connect-timeout", "30", "--retry", "2", "--max-filesize", str(max_bytes),
            "--output", str(path), url], cwd=cwd, stdout=f, stderr=f, check=False)
    require(rv.returncode == 0 and path.is_file(), "OFFICIAL_DOWNLOAD_FAILED")
    with path.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    require(actual == expected, "ARCHIVE_OR_INSTALLER_SHA256_MISMATCH")

def inspect_zip(z):
    entries, paths, launchers = [], set(), []
    total = 0
    for info in z.infolist():
        name = info.orig_filename
        plain = name[:-1] if name.endswith("/") else name
        parts = plain.split("/")
        require(all(p not in ("", ".", "..") for p in parts) and
            not any(c in plain for c in ("\\", ":", "\x00")) and
            all(ord(c)>=32 and ord(c)!=127 for c in plain), "UNSAFE_ZIP_PATH")
        require(not info.flag_bits & 1, "ENCRYPTED_ZIP_ENTRY")
        unix_type = stat.S_IFMT(info.external_attr >> 16)
        require(unix_type in (0, stat.S_IFREG, stat.S_IFDIR), "NONREGULAR_ZIP_ENTRY")
        p = PurePosixPath(plain)
        require(p not in paths, "DUPLICATE_ZIP_ENTRY")
        paths.add(p)
        entries.append((info, p))
        total += info.file_size
        if p.name.lower() == "startserver.sh" and not info.is_dir():
            launchers.append(p)
    require(len(launchers) == 1 and len(launchers[0].parts) <= 2, "SERVER_LAUNCHER_MISSING_OR_AMBIGUOUS")
    root = launchers[0].parent
    mods = [p for i,p in entries if not i.is_dir() and root/"mods" in p.parents and p.suffix == ".jar"]
    require(len(mods) >= 300 and any(root/"kubejs" in p.parents for p in paths)
            and any(root/"config" in p.parents for p in paths), "SERVER_PACK_STRUCTURE_MISMATCH")
    text = z.read(str(launchers[0])).decode("utf8").replace("\r", "")
    require(re.search(r"(?m)^\s*(?:export\s+)?NEOFORGE_VERSION\s*=\s*['\"]?21\.1\.268['\"]?\s*$", text),
            "RELEASE_NEOFORGE_VERSION_MISMATCH")
    return entries, root, total, len(mods)

def extract(z, entries, path):
    for info, relative in entries:
        dst = path.joinpath(*relative.parts)
        if info.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            with dst.open("xb") as f, z.open(info) as src:
                shutil.copyfileobj(src, f, 1024 ** 2)

def set_properties(root):
    p = root/"server.properties"
    data = p.read_text(encoding="iso-8859-1") if p.is_file() else (
        "allow-flight=true\nmotd=All the Mods 10\nmax-tick-time=180000\nsimulation-distance=5\nview-distance=8\n")
    overrides = {
        "server-ip":"127.0.0.1", "server-port":str(PORT), "online-mode":"true",
        "enable-rcon":"false", "enable-query":"false", "enable-jmx-monitoring":"false",
        "level-name":WORLD, "level-seed":"", "white-list":"true",
    }
    keys = set(overrides)
    lines = [line for line in data.splitlines() if not re.split(r"\s*[=:]\s*|\s+",line.lstrip(),maxsplit=1)[0] in keys]
    lines += [f"{k}={v}" for k,v in overrides.items()]
    p.write_text("\n".join(lines)+"\n", encoding="iso-8859-1")

def ns_prefix():
    user = pwd.getpwuid(os.getuid()).pw_name
    require(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_\-]*",user), "RUNNER_USER_UNEXPECTED")
    # No network device except lo in the dedicated server's new network namespace.
    # Keep the process unprivileged after bringing the new loopback up.
    return ["sudo", "-n", "unshare", "--net", "--", "bash", "-eu", "-c",
        'ip link set lo up; [ "$(ip -o link show | wc -l)" -eq 1 ]; '
        'exec runuser -u "$1" -- setpriv --no-new-privs "${@:2}"', "bash", user]

def wait_log(proc, log_fd, pattern, seconds, code):
    deadline = time.monotonic()+seconds
    residual = b""
    while time.monotonic() < deadline:
        buf = residual+log_fd.read(1024**2)
        if pattern.search(buf):
            return
        residual = buf[-512:]
        require(proc.poll() is None, code+"_PROCESS_EXITED")
        require(shutil.disk_usage(log_fd.name).free >= GiB,"FREE_DISK_DURING_BOOT")
        time.sleep(.25)
    raise Blocked(code+"_TIMEOUT")

def send(proc, command):
    require(proc.stdin is not None and proc.poll() is None,"CONSOLE_CLOSED")
    proc.stdin.write(command.encode("ascii")+b"\n")
    proc.stdin.flush()

def clean_stop(proc, reader):
    send(proc, "stop")
    proc.wait(timeout=180)
    require(proc.returncode == 0, "STOP_NONZERO")
    require(SAVED.search(reader.read()), "CLEAN_SAVE_LOG_ABSENT")

def run_boot(arguments, root, raw_log, index):
    with raw_log.open("wb") as fout, raw_log.open("rb") as reader:
        proc = subprocess.Popen(arguments,cwd=root,stdin=subprocess.PIPE,stdout=fout,
                                stderr=subprocess.STDOUT,start_new_session=True)
        try:
            report(f"boot{index}")
            wait_log(proc, reader, DONE, 1250, "DONE_UNSEEN")
            report(f"done{index}")
            if index == 1:
                send(proc, "scoreboard objectives add atmcitest dummy")
                send(proc, "scoreboard players set persist_atm10 atmcitest 87")
            send(proc, "scoreboard players get persist_atm10 atmcitest")
            wait_log(proc,reader,SCORE,40,"PERSISTENCE_CANARY_UNSEEN")
            if index == 2:
                report("persisted")
            clean_stop(proc,reader)
            level = root/WORLD/"level.dat"
            require(level.is_file() and level.stat().st_size > 10 and
                    (root/WORLD/"data"/"scoreboard.dat").is_file(),"SAVED_WORLD_FILES_MISSING")
            report(f"saved{index}")
        finally:
            if proc.poll() is None:
                try:
                    send(proc, "stop")
                    proc.wait(timeout=45)
                except (OSError, Blocked, subprocess.TimeoutExpired):
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                        proc.wait(timeout=15)
                    except ProcessLookupError:
                        pass
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()

def main(audit):
    report("preflight")
    require(audit or os.getenv("ATM10_EULA_ACCEPTED") == "true", "EULA_CONFIRMATION_REQUIRED")
    with tempfile.TemporaryDirectory(prefix="atm10-ci-",dir=os.environ.get("RUNNER_TEMP")) as temp:
        tmp = Path(temp)
        arc, net_log = tmp/"upstream.zip", tmp/"download.raw.log"
        require(shutil.disk_usage(tmp).free >= SERVER_BYTES+RESERVE, "FREE_DISK_BEFORE_DOWNLOAD")
        download(SERVER_URL, arc, SERVER_BYTES, SERVER_SHA, tmp, net_log)
        require(arc.stat().st_size==SERVER_BYTES, "SERVER_ZIP_BYTES_MISMATCH")
        with zipfile.ZipFile(arc) as z:
            entries, root_in_zip, expanded, mods = inspect_zip(z)
            free = shutil.disk_usage(tmp).free
            require(free >= expanded+RESERVE,"FREE_DISK_BEFORE_EXTRACTION")
            report("archive", zip_bytes=SERVER_BYTES, expanded_bytes=expanded, mod_jars=mods,
                   free_before_extraction_bytes=free)
            if audit:
                report("audit")
                return
            path = tmp/"instance"
            path.mkdir()
            extract(z,entries,path)
        arc.unlink()
        root = path.joinpath(*root_in_zip.parts)
        require(not (root/WORLD).exists(),"WORLD_NOT_NEW")
        require(shutil.disk_usage(root).free >= RESERVE,"FREE_DISK_BEFORE_INSTALLER")
        memoryline = re.search(r"(?m)^MemAvailable:\s+(\d+)\s+kB",Path("/proc/meminfo").read_text())
        require(memoryline and int(memoryline[1])*1024 >= 12*GiB, "MEMORY_AVAILABLE_BELOW_12_GIB")
        java_home = os.environ.get("JAVA_HOME_21_X64", "")
        require(bool(java_home), "JAVA_21_NOT_AVAILABLE")
        java = str(Path(java_home)/"bin"/"java")
        v = subprocess.run([java,"-version"],stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=20)
        require(v.returncode == 0 and re.search(rb'version "21(?:[.+"]|$)',v.stdout),"JAVA_NOT_21")
        installer = root/INSTALLER
        with installer.open("rb") as f:
            require(hashlib.file_digest(f,"sha256").hexdigest()==INSTALLER_SHA, "BUNDLED_INSTALLER_HASH_MISMATCH")
        with (tmp/"installer.raw.log").open("wb") as f:
            ret = subprocess.run([java,"-jar",str(installer),"-installServer"],cwd=root,
                                 stdout=f,stderr=f,timeout=900,check=False)
        unix_args = root/f"libraries/net/neoforged/neoforge/{VERSION}/unix_args.txt"
        require(ret.returncode == 0 and unix_args.is_file(),"NEOFORGE_INSTALLER_FAILED")
        report("installer")
        set_properties(root)
        (root/"eula.txt").write_text("eula=true\n",encoding="ascii")
        prefix = ns_prefix()
        args = prefix+[java, "-Xms2G","-Xmx9G","-Djava.net.preferIPv4Stack=true",
                       "@"+str(unix_args),"nogui"]
        run_boot(args,root,tmp/"boot1.raw.log",1)
        require(shutil.disk_usage(root).free >= RESERVE,"FREE_DISK_BEFORE_RESTART")
        run_boot(args,root,tmp/"boot2.raw.log",2)
        report("success")

if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    p = argparse.ArgumentParser()
    p.add_argument("--audit", action="store_true")
    args = p.parse_args()
    try:
        main(args.audit)
    except Blocked as exc:
        # Every Blocked code is an internal constant, never from third-party output.
        print(f"ATM10 stopped: {exc}",flush=True)
        raise SystemExit(1)
    except (Exception,KeyboardInterrupt) as exc:
        # Do not leak URLs from HTTP exceptions, local paths, or mod log payloads.
        print(f"ATM10 stopped: LOCAL_{type(exc).__name__}",flush=True)
        raise SystemExit(1)
