"""Independently bind the game to reviewed object IDs before executing it, including with secrets."""
from enum import Enum
from hashlib import sha1,sha256
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from urllib.parse import urlsplit

GAME_SHA="e53f5d469245aa50e8d54bc6070bde4112e49b5c"
GAME_TREE="b6065478eb51445882ce7d317b802a38a809e4c9"
HOST_REPO="rjs2333/CraftAI-Test-Lab"
WORKFLOW=HOST_REPO+"/.github/workflows/craftai-live-enrichment-primary.yml@refs/heads/main"
ENTRY="qa/enrichment-primary-live/"
BOOT={
    "stage_bootstrap.py":"f6b9404269d1bdc2dccd1e13a259be412990ded4a43ebac18df91ba4f9613ca7",
    "prepare.py":"51ff8edd44297dce9356e106feea30994958fd1b8111045df7dc1cf8b263b850",
    "protected_bootstrap.py":"875b744045c636a7e0d7ccc7118ea661c30b9e4586035ec3d6f97988143cc16c",
    "provider.py":"c2b2366a5f199bc9abd2526b33fbb1e60712dacfc44b565858b489c218adf2a1",
}
CLIENT={"client.py":"eb991872f1a973f2cf0e93a92d77c0a75db8f7c820c5f2ddeffe06ecbfcbe1e6",
        "wire.py":"4fffc4b95a439a5c5c716399f8496886ba9afbb4a10b975505272b7d98941f45"}
JARS={
    "craftai-worksite-observer-0.2.1-flint-trial-enrichment-owner-267.jar":"c637f27e0b0fdffb6b0da6832c3c396389a78ae3e37010d147b787cefd8ab079",
    "craftai-enrichment-single-isolated-witness.jar":"4fe27c64213507d4caf1ed162d94fa2c8e13da3dbf835a72ef255ee1e2d1afd2",
    "Mekanism-1.21.1-10.7.19.85.jar":"004dbc9f3106f4d192aeaa1ee1190dd16ec9ca8059ed3d093b80034f4c574f43",
    "mineai-0.1.4-neoforge-1.21.1.jar":"192af40b070bc8be9b20e447efeffa1115a066b3d5bb7dc2b50544f648f46969",
}
HMC="a343a7c51e48c566a5cd408bd0012ddf091ea105ecc31daff00af600d3a7218a"
STOCK={
    "versions/neoforge-21.1.267/neoforge-21.1.267.json":"cba7cf63090340ba32670ac337652581a031168effee00b4a629039484ebfd34",
    "versions/1.21.1/1.21.1.json":"1f5f480e653e64eef1a7b68641b7c28dbf3b2a7f2884847a9058c21a7919d991",
    "versions/1.21.1/1.21.1.jar":"499f6897d1837516680f3114072d8106e11c9adcd933fe5cf051b551089b0c99",
}
COPY={
    "enrichment-single-isolated":("derive_single.py","closeout.py","close_status.py","driver.py","inside.py","safe_tree.py","supervisor.py"),
    "enrichment-blind-local-sdk":("closeout.py","derive_live.py","scorer.py"),
    "enrichment-owner-profile":("run_review_display.py","drive_plan.py"),
    "enrichment-owner-lua-seam":("read_native.py","seam_diag.py"),
    "enrichment-owner-physical":("drive_local_xvfb.py","one_shot.py","run_display.py","verify_scope.py","stage_diag.py"),
}
CLEAN={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C.UTF-8","GIT_TERMINAL_PROMPT":"0",
       "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_NO_REPLACE_OBJECTS":"1"}
CONTROL_ROOT=Path(__file__).resolve().parents[2]
HEX=re.compile("[a-f0-9]{40}")
SECRETS=("APPROVED_PRIMARY_KEY","APPROVED_PRIMARY_URL","APPROVED_PRIMARY_MODEL","LIVE_EXACT_GRANT")


class CheckPoint(Enum):
    ARGUMENTS="arguments"
    APPROVAL="approval"
    CONTROL_HEAD="control_head"
    RUNNER_PATHS="runner_paths"
    STAGE_SOURCE="stage_source"
    STAGE_ENTRY="stage_entry"
    STAGE_RESULT="stage_result"
    CHECK_KEYLESS="check_keyless"
    GAME_TREE="game_tree"
    PLAN_NONCE="plan_nonce"
    PLAN_FENCE="plan_fence"
    GAME_LAYOUT="game_layout"
    MOD_FILE="mod_file"
    MOD_DIGEST="mod_digest"
    LAUNCHER_PIN="launcher_pin"
    DEPENDENCY_PINS="dependency_pins"
    SOURCE_OVERLAY="source_overlay"
    STOCK_PROFILE="stock_profile"
    LAUNCHER_CONFIG="launcher_config"
    GAME_OPTIONS="game_options"
    PRIMARY_URL_MISSING="primary_url_missing"
    PRIMARY_MODEL_MISSING="primary_model_missing"
    PRIMARY_ROUTE_SYNTAX="primary_route_syntax"
    ADAPTER_PINS="adapter_pins"
    RUN_CHECK="run_check"
    RUN_INPUT="run_input"
    PROTECTED_ENTRY="protected_entry"


# Single-use trusted CLI, never a provider or game-controlled value.
_point=CheckPoint.ARGUMENTS


def at(point):
    global _point
    _point=point


def failure():
    return "FAIL trusted live gate stage="+_point.value


def need(ok):
    if not ok: raise ValueError("trusted_gate_rejected")


def root(path):
    need(path.is_absolute() and path.resolve()==path and path.is_dir() and not path.is_symlink())
    return path


def safe_file(path,cap,allow_empty=False):
    need(path.is_absolute() and path.resolve()==path and not path.is_symlink())
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as stream:
        s=os.fstat(stream.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_nlink==1 and (0 if allow_empty else 1)<=s.st_size<=cap
             and not stat.S_IMODE(s.st_mode)&0o022)
        data=stream.read(cap+1)
        end=os.fstat(stream.fileno())
        need(len(data)==s.st_size and (end.st_size,end.st_mtime_ns,end.st_ctime_ns)==(s.st_size,s.st_mtime_ns,s.st_ctime_ns))
        return data


def git(where,*args):
    return subprocess.run(["/usr/bin/git","-c","core.hooksPath=/dev/null","-c","credential.helper=",*args],
            cwd=where,env=CLEAN,check=True,timeout=45,close_fds=True,stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL).stdout


def expected_input(candidate):
    need(candidate==GAME_SHA)


def verify_objects(where,candidate):
    expected_input(candidate)
    need(git(where,"cat-file","-t",GAME_SHA)==b"commit\n"
         and git(where,"rev-parse",GAME_SHA+"^{tree}").strip()==GAME_TREE.encode())


def directories(path,ignore_git=False):
    disks=set()
    for here,dirs,files in os.walk(path,followlinks=False):
        at=Path(here)
        if ignore_git and at==path:
            if ".git" in dirs: dirs.remove(".git")
            if ".git" in files: files.remove(".git")
        for name in dirs:
            need(not (at/name).is_symlink())
        for name in files:
            file=at/name
            need(not file.is_symlink())
            disks.add(file.relative_to(path).as_posix())
    return disks


def verify_game(where,candidate):
    root(where)
    verify_objects(where,candidate)
    need(git(where,"rev-parse","HEAD").strip()==GAME_SHA.encode())
    tree=git(where,"ls-tree","-rz","--full-tree",GAME_TREE)
    tracked=set()
    for row in tree.rstrip(b"\0").split(b"\0"):
        prefix,rel=row.split(b"\t",1)
        mode,kind,identity=prefix.split()
        name=rel.decode("utf-8","strict")
        need(kind==b"blob" and mode in (b"100644",b"100755") and name not in tracked
             and all(ord(c)>=32 and ord(c)!=127 and c!="\\" for c in name) and
             all(part not in {"",".","..",".git"} for part in name.split("/")))
        file=where/name
        data=safe_file(file,4*1024*1024,allow_empty=True)
        need(file.is_file() and file.resolve()==file and file.stat().st_uid==os.getuid()
             and file.stat().st_nlink==1 and not file.stat().st_mode&0o022
             and bool(file.stat().st_mode&0o111)==(mode==b"100755")
             and sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest().encode()==identity)
        tracked.add(name)
    need(directories(where,ignore_git=True)==tracked)
    for name,digest in BOOT.items():
        need(sha256(safe_file(where/ENTRY/name,65536)).hexdigest()==digest)


def selected_route(environ):
    raw=environ.get("APPROVED_PRIMARY_URL","")
    model=environ.get("APPROVED_PRIMARY_MODEL","")
    at(CheckPoint.PRIMARY_URL_MISSING)
    need(bool(raw))
    at(CheckPoint.PRIMARY_MODEL_MISSING)
    need(bool(model))
    at(CheckPoint.PRIMARY_ROUTE_SYNTAX)
    need(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,119}",model)
         and not any(ord(c)<=32 or ord(c)==127 for c in raw))
    url=urlsplit(raw)
    need(url.scheme=="https" and not any((url.username,url.password,url.query,url.fragment))
         and url.port in (None,443)
         and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*",url.hostname or "")
         and re.fullmatch(r"/[A-Za-z0-9_./~-]*",url.path or "/")
         and not any(part in (".","..") for part in url.path.split("/")))
    # This lane validates the configured protected route's syntax. It does not
    # independently pin that destination to a historical config.


def approved_run(env,candidate):
    expected_input(candidate)
    sha=env.get("GITHUB_SHA","")
    rid=env.get("GITHUB_RUN_ID","")
    need(env.get("GITHUB_REPOSITORY")==HOST_REPO and env.get("GITHUB_ACTIONS")=="true"
         and env.get("GITHUB_REF")=="refs/heads/main" and env.get("GITHUB_WORKFLOW_REF")==WORKFLOW
         and env.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and env.get("GITHUB_RUN_ATTEMPT")=="1"
         and env.get("RUNNER_ENVIRONMENT")=="github-hosted" and env.get("GITHUB_JOB")=="primary"
         and env.get("RUNNER_DEBUG")!="1" and env.get("LIVE_BUDGET_APPROVED")=="true"
         and env.get("LIVE_APPROVAL")=="success" and re.fullmatch("[1-9][0-9]{0,19}",rid)
         and HEX.fullmatch(sha) and sha==env.get("GITHUB_WORKFLOW_SHA")==env.get("LIVE_REVIEWED_WORKFLOW_SHA")
         and env.get("LIVE_REVIEWED_GAME_SHA")==GAME_SHA)
    return rid,sha


def verify_materials(repo,plan):
    at(CheckPoint.PLAN_NONCE)
    root(plan)
    nonce,candidate=safe_file(plan/"keyless-plan",128).decode("ascii").strip().split()
    need(re.fullmatch("[a-f0-9]{16}",nonce) and candidate==GAME_SHA)
    at(CheckPoint.PLAN_FENCE)
    for name in ("work","envelope","fence"): root(plan/name)
    need(not any((plan/"fence").iterdir()))
    at(CheckPoint.GAME_LAYOUT)
    home=root(plan/"work"/("single-native-isolation-r1."+nonce[:8]))
    mods=root(home/"game/mods")
    need(set(os.listdir(mods))==set(JARS) and set(os.listdir(home/"game"))=={"mods","options.txt"})
    for name,digest in JARS.items():
        at(CheckPoint.MOD_FILE)
        data=safe_file(mods/name,96*1024*1024)
        at(CheckPoint.MOD_DIGEST)
        need(sha256(data).hexdigest()==digest)
    at(CheckPoint.LAUNCHER_PIN)
    need(sha256(safe_file(home/"headlessmc.jar",96*1024*1024)).hexdigest()==HMC)
    at(CheckPoint.DEPENDENCY_PINS)
    lock=safe_file(repo/"dependencies.sha256",64*1024).decode("ascii").splitlines()
    need(len(lock)==17)
    for line in lock:
        expected,name=line.split("  ",1)
        need(sha256(safe_file(home/"inputs"/name,96*1024*1024)).hexdigest()==expected)
    at(CheckPoint.SOURCE_OVERLAY)
    copied=root(plan/"envelope/source")
    want={"qa/"+directory+"/"+name for directory,names in COPY.items() for name in names}
    need(directories(copied)==want)
    for rel in want:
        need(safe_file(copied/rel,256*1024)==safe_file(repo/rel,256*1024))
    at(CheckPoint.STOCK_PROFILE)
    for rel,digest in STOCK.items():
        need(sha256(safe_file(home/"inputs/mc"/rel,96*1024*1024)).hexdigest()==digest)
    at(CheckPoint.LAUNCHER_CONFIG)
    expected_config=(
        "hmc.java.versions=/jdk21\n"
        f"hmc.files.game=/work/{home.name}/game\n"
        "hmc.files.game-for-each-version=false\n"
        f"hmc.files.mc=/work/{home.name}/inputs/mc\n"
        "hmc.files.mc-detect=false\n"
        "hmc.jline.enabled=false\n"
        "hmc.launcher.crash-report-watcher=true\n").encode()
    need(safe_file(home/"hmc/config.properties",4096)==expected_config)
    at(CheckPoint.GAME_OPTIONS)
    need(safe_file(home/"game/options.txt",4096)==b"onboardAccessibility:false\npauseOnLostFocus:false\n")


def launch(step,candidate):
    env=os.environ
    at(CheckPoint.APPROVAL)
    rid,sha=approved_run(env,candidate)
    at(CheckPoint.CONTROL_HEAD)
    need(git(CONTROL_ROOT,"rev-parse","HEAD").strip()==sha.encode())
    at(CheckPoint.RUNNER_PATHS)
    tmp=root(Path(env["RUNNER_TEMP"]))
    repo=tmp/"craftai-reviewed-source"
    clean=CLEAN|{k:env[k] for k in ("RUNNER_TEMP","JAVA_HOME_21_X64","JAVA_HOME_25_X64")}
    if step=="stage":
        at(CheckPoint.STAGE_SOURCE)
        need(not any(k in env for k in SECRETS))
        repo.mkdir(mode=0o700)
        git(repo,"init","-q")
        git(repo,"fetch","--no-tags","--no-recurse-submodules","--no-write-fetch-head",
            "https://github.com/rjs2333/CraftAI.git",GAME_SHA)
        verify_objects(repo,candidate) # before any worktree or Python is created/executed
        git(repo,"checkout","--detach",GAME_SHA)
        verify_game(repo,candidate)
        at(CheckPoint.STAGE_ENTRY)
        os.execve("/usr/bin/python3",["/usr/bin/python3","-IB",str(repo/ENTRY/"stage_bootstrap.py"),GAME_SHA],
                  clean|{"GITHUB_REPOSITORY":HOST_REPO,"GITHUB_JOB":"primary","GITHUB_RUN_ATTEMPT":"1",
                         "GITHUB_EVENT_NAME":"workflow_dispatch","RUNNER_ENVIRONMENT":"github-hosted",
                         "LIVE_STAGE_MODE":"keyless-trusted-stage"})
    at(CheckPoint.STAGE_RESULT)
    need(step in ("check","run") and env.get("LIVE_KEYLESS_STAGE")=="success")
    at(CheckPoint.CHECK_KEYLESS)
    if step=="check": need("APPROVED_PRIMARY_KEY" not in env and "LIVE_EXACT_GRANT" not in env)
    at(CheckPoint.GAME_TREE)
    verify_game(repo,candidate)
    verify_materials(repo,tmp/"craftai-live-single-primary-plan")
    selected_route(env) # no key needed, route remains nonpublic
    at(CheckPoint.ADAPTER_PINS)
    adapters=CONTROL_ROOT/"qa/bag-gap-protected"
    for name,digest in CLIENT.items(): need(sha256(safe_file(adapters/name,65536)).hexdigest()==digest)
    if step=="check":
        print("PASS pinned game, staged jars and entry; configured protected route syntax valid")
        return
    at(CheckPoint.RUN_CHECK)
    need(env.get("LIVE_KEYLESS_CHECK")=="success")
    at(CheckPoint.RUN_INPUT)
    need("LIVE_EXACT_GRANT" not in env and bool(env.get("APPROVED_PRIMARY_KEY")))
    # The audited host Python inherits the key, never the staged game's subprocesses.
    at(CheckPoint.PROTECTED_ENTRY)
    permitted=("GITHUB_ACTIONS","GITHUB_REPOSITORY","GITHUB_REF","GITHUB_WORKFLOW_REF","GITHUB_WORKFLOW_SHA",
       "GITHUB_EVENT_NAME","GITHUB_RUN_ATTEMPT","GITHUB_JOB","RUNNER_ENVIRONMENT","LIVE_BUDGET_APPROVED","LIVE_APPROVAL",
       "LIVE_KEYLESS_STAGE","GITHUB_RUN_ID","GITHUB_SHA","LIVE_REVIEWED_WORKFLOW_SHA","LIVE_REVIEWED_GAME_SHA",
       "APPROVED_PRIMARY_URL","APPROVED_PRIMARY_MODEL","APPROVED_PRIMARY_KEY")
    last=clean|{key:env[key] for key in permitted}|{
        "LIVE_EXACT_GRANT":f"{rid}:{sha}:{GAME_SHA}", "LIVE_ADAPTERS_DIR":str(adapters)}
    os.execve("/usr/bin/python3",["/usr/bin/python3","-IB",str(repo/ENTRY/"protected_bootstrap.py"),GAME_SHA],last)


if __name__=="__main__":
    try:
        need(len(sys.argv)==3)
        launch(*sys.argv[1:])
    except Exception: raise SystemExit(failure()) from None
