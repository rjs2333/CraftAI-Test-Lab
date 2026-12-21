#!/usr/bin/env python3
"""Keyless GitHub runner: build, one .268 client session, independent Anvil closeout."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
KIT_COMMIT = "74bd041e0f448aa36547c1138e3b723f2d83f7bb"
NBT_COMMIT = "2c61f63c0780485088d82d171978eda1c210a643"
PRODUCT_JAR = "worksite-observer-0.2.1-flint-trial-nf268-neoforge-1.21.1.jar"
MINEAI = "mineai-0.1.4-neoforge-1.21.1.jar"
NESTED = "META-INF/jarjar/com.dwinovo.numen.api.numen_api-neoforge-1.21.1-0.1.4.jar"
NESTED_SHA = "bab412612b6535ec817ab8c032cf085485933e8621c1052840ecc6e72df0535e"
WITNESS = "craftai-p0-witness.jar"
MEK = "Mekanism-1.21.1-10.7.19.85.jar"
SOURCE = HERE / "native/craftai/qa"

def require(condition, code):
    if not condition:
        raise ValueError(code)

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def git(path, *args):
    return subprocess.check_output(["git","-C",str(path),*args],text=True).strip()

def exact_ref(path, expected):
    require(re.fullmatch("[a-f0-9]{40}", expected) is not None, "invalid_pinned_ref")
    require(git(path,"rev-parse","HEAD")==expected and not git(path,"status","--porcelain","--untracked-files=no"),
            "pinned_checkout_mismatch")

def read_profile(path):
    profile = json.loads(path.read_text())
    require(profile["id"] == "neoforge-21.1.268" and profile["inheritsFrom"] == "1.21.1"
            and profile["mainClass"] == "cpw.mods.bootstraplauncher.BootstrapLauncher", "unexpected_runtime_profile")
    game_args = profile["arguments"]["game"]
    require(any(game_args[i:i+2] == ["--fml.neoForgeVersion","21.1.268"] for i in range(len(game_args))),
            "unexpected_runtime_loader")

def stage_helpers(kit, nbt, dest):
    workshop = kit/"qa/workshop-268-live"
    shared = nbt/"qa/wave1-magic-shared/read_native.py"
    rows = dict(line.split("  ",1)[::-1] for line in (workshop/"shared-source.sha256").read_text().splitlines())
    require(digest(shared)==rows["read_native.py"],"pinned_nbt_input")
    code = shared.read_text()
    needle = "    stream = io.BytesIO(raw)"
    require(code.count(needle)==1,"pinned_nbt_shape")
    code = code.replace(needle,"    return nbt_data(raw)\n\n\ndef nbt_data(raw):\n"
                        "    need(len(raw)<=LIMIT,\"native save too large\")\n    stream = io.BytesIO(raw)",1)
    (dest/"read_native.py").write_text(code)
    shutil.copyfile(kit/"qa/layout-preview-live/layout_native.py",dest/"layout_native.py")
    return workshop

def runtime_reader(workshop):
    spec = importlib.util.spec_from_file_location("p0_pinned_download",workshop/"fetch-runtime.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module

def build_witness(out, inputs, product, mek, java):
    mine = inputs/"game/mods"/MINEAI
    nested = out/"numen-api.jar"
    with zipfile.ZipFile(mine) as zipped:
        data = zipped.read(NESTED)
    require(hashlib.sha256(data).hexdigest()==NESTED_SHA,"numen_api_digest")
    nested.write_bytes(data)
    cp = [mine, nested, product, mek, *sorted((inputs/"mc/libraries").rglob("*.jar"))]
    # Respect the 16-file SDK lock even after client prefetch adds unrelated libraries.
    locked = set(line.split("  ",1)[1] for line in (product.parents[1]/"dependencies.sha256").read_text().splitlines())
    cp = cp[:4]+[p for p in cp[4:] if p.relative_to(inputs).as_posix() in locked]
    classes = out/"classes"; classes.mkdir()
    subprocess.run([str(java),"-Xmx384m","--module","jdk.compiler/com.sun.tools.javac.Main","-proc:none",
                    "-source","21","-target","21","-encoding","UTF-8","-cp",os.pathsep.join(map(str,cp)),
                    "-d",str(classes),*map(str,sorted(SOURCE.glob("*.java")))],check=True,timeout=90)
    require((classes/"craftai/qa/P0GameFixture.class").is_file(),"fixture_entry_missing")
    with zipfile.ZipFile(out/WITNESS,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        paths = sorted((p.relative_to(classes).as_posix(),p) for p in classes.rglob("*.class"))
        paths.append(("META-INF/neoforge.mods.toml",HERE/"resources/META-INF/neoforge.mods.toml"))
        for name,path in paths:
            z.writestr(zipfile.ZipInfo(name),path.read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
    return out/WITNESS

def script_for(path, env, command):
    import shlex
    args = ["env","-i", *(f"{k}={v}" for k,v in env.items()), *command]
    path.write_text("#!/usr/bin/env bash\nexec "+shlex.join(map(str,args))+"\n")
    path.chmod(0o700)

def stage_log(stage, proc, home, **kwargs):
    with (home/(stage+".private.log")).open("xb") as log:
        result = subprocess.run(proc,stdout=log,stderr=subprocess.STDOUT,check=False,**kwargs)
    require(result.returncode==0,stage)
    print("PASS "+stage,flush=True)

def host_state(path,root):
    from startup_diagnostics import bounded_log
    for line in bounded_log(path,root=root).splitlines():
        match=re.search(r"P0_HOST (open_world|same_body_and_save|delivery_order_bound|save_written|failed_(?:client|server))$",line)
        if match:
            print("P0_HOST "+match[1],flush=True)


def artifact(report, bundle, product, witness, target, current_ref, model=None, world=None, world_ref=None):
    # Known test counters/readings only. No console, worlds, IDs, paths, or credentials in artifact uploads.
    report["tested_commit"] = current_ref
    report["product_sha256"] = digest(product)
    report["witness_sha256"] = digest(witness)
    report["model_called"] = False
    action_path=bundle.with_name("p0-native-actions.json")
    require(action_path.is_file() and not action_path.is_symlink()
            and 0 < action_path.stat().st_size <= 16*1024,"missing_native_action_proof")
    actions=json.loads(action_path.read_text())
    expected=[("TAKE_READY","taken",2),("DEPOSIT","blocked",6),("FEED_FRESH","fed",1),
              ("TAKE_READY","taken",2),("DEPOSIT","completed",8)]
    require(isinstance(actions,list) and len(actions)==len(expected),"invalid_native_action_proof")
    ids=set()
    last=-1
    for row, want in zip(actions,expected):
        require(set(row)=={"action","callback","native_owner_replied","state","quantity","tick"}
                and (row["action"],row["state"],row["quantity"])==want
                and isinstance(row["callback"],str) and re.fullmatch(r"qa-p0-native-[1-9][0-9]*",row["callback"])
                and row["callback"] not in ids and type(row["native_owner_replied"]) is bool
                and type(row["tick"]) is int and row["tick"] > last,"invalid_native_action_proof")
        last=row["tick"]
        ids.add(row["callback"])
    report["native_delivery_actions"]=actions
    if world is not None:
        require(world.error is None and len(world.records)==6 and
                 [r["native_callback"] for r in world.records[1:]]==[a["callback"] for a in actions],
                 "invalid_world_native_join")
        report["registered_world_delivery_calls"]=world.records
        report["tested_world_commit"]=world_ref

    if model is not None:
        require(model.error is None and model.started==6 and
                [d["action"] for d in model.decisions]==["start","take","put","feed","take","put"],"model_tool_receipts")
        report["model_saved_readback"]=model.final(report)
        report["model_called"]=True
        report["model_provider_identity_verified"]=True
        report["model_attempts"]=model.started
        report["model_native_actions"]=[
            dict(d, native_callback=a["callback"], native_state=a["state"], native_result_quantity=a["quantity"])
            for a,d in zip(actions,model.decisions[1:])]
        report["model_order_tool"]=model.decisions[0]
        report["model_scope"]="natural_order_and_all_five_native_actions_with_independent_saved_readback"

    payload=json.loads(bundle.read_text())
    report["sdk_samples"] = []
    for row in payload["observation"]:
        reading, stage = row["reading"], row["stage"]
        report["sdk_samples"].append({
            "stage":stage, "tool":row["tool"], "tick":reading["tick"], "delivery_quantity":reading["delivery_quantity"],
            "batch_state":reading["batch_state"], "native_output_warning":reading["native_output_warning"],
            "input":{k:reading["input"][k] for k in ("item","quantity")},
            "output":{k:reading["output"][k] for k in ("item","quantity")},
        })
    report["diagnostic_samples"] = []
    for row in payload["diagnosis_lua"]:
        reading=row["reading"]
        report["diagnostic_samples"].append({"case_index":row["case_index"],"tool":row["tool"],**{
            k:reading[k] for k in ("tick","state","evidence","probe","finding","probes","used_hint")
        }})
    with target.open("x") as f:
        json.dump(report, f, ensure_ascii=False, sort_keys=True, indent=2)
        f.write("\n")

PRIMARY_ENV = ("APPROVED_PRIMARY_URL","APPROVED_PRIMARY_MODEL","APPROVED_PRIMARY_KEY")


def detach_primary_environment():
    # Child processes receive os.environ by default (including raw Git and the first
    # launcher shell). Keep the only copy used by the Python broker out of that env
    # before even checking refs. The supervisor's original process image remains
    # outside the game namespace.
    return {name: os.environ.pop(name, None) for name in PRIMARY_ENV}


def run(args):
    primary = detach_primary_environment()
    world_ref=None
    if args.world:
        pinned=json.loads((HERE/"world-ref.json").read_text())
        require(type(pinned) is dict and set(pinned)=={"commit","tree"}
                and re.fullmatch("[a-f0-9]{40}",pinned["tree"]),"invalid_world_pin")
        world_ref=pinned["commit"]
        exact_ref(args.world,world_ref)
        require(git(args.world,"rev-parse","HEAD^{tree}")==pinned["tree"],"pinned_world_tree_mismatch")
        require((args.world/"scripts/p0-world-model-runner.mjs").is_file(),"world_broker_missing")
    if args.real_model:
        require(args.world is not None,"registered_world_required_for_model")

    committed=(HERE/"product-ref.txt").read_text().strip()
    exact_ref(args.product,committed)
    exact_ref(args.kit,KIT_COMMIT)
    exact_ref(args.nbt,NBT_COMMIT)
    require(not args.report.exists() and not args.report.is_symlink(),"report_exists")
    require(args.stage_only or (SOURCE/"P0ProductRuntime.java").is_file(),"product_runtime_missing")
    if not args.stage_only:
        require(os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted"
                and os.getenv("GITHUB_REPOSITORY")=="rjs2333/CraftAI-Test-Lab","github_hosted_runner_required")
    if args.real_model:
        require(not args.stage_only and os.getenv("GITHUB_EVENT_NAME")=="workflow_dispatch"
                and os.getenv("GITHUB_RUN_ATTEMPT")=="1" and os.getenv("LIVE_APPROVAL")=="success"
                and os.getenv("GITHUB_JOB")=="primary" and os.getenv("GITHUB_REF")=="refs/heads/main"
                and os.getenv("GITHUB_WORKFLOW_REF")==
                    "rjs2333/CraftAI-Test-Lab/.github/workflows/craftai-p0-real-model-same-world.yml@refs/heads/main"
                and os.getenv("P0_PRIMARY_ATTEMPT_CAP")=="7"
                and os.getenv("P0_ISOLATION_PREFLIGHT")=="success" and os.getenv("RUNNER_DEBUG")!="1",
                "protected_primary_dispatch_required")
    j21=Path(os.environ["JAVA_HOME_21_X64"])/"bin/java"
    j25=j21 if args.stage_only else Path(os.environ["JAVA_HOME_25_X64"])/"bin/java"
    require(j21.is_file() and j25.is_file(),"jdk_paths")
    if args.isolation_preflight:
        from real_model_isolation import preflight
        preflight(args.tmp,j21,j25)
        print("PASS p0_keyless_isolation_preflight",flush=True)
        return
    home=Path(tempfile.mkdtemp(prefix="craftai-p0-one-world.",dir=args.tmp)).resolve()
    stage=home/"stage"; stage.mkdir()
    game=stage/"game"; mods=game/"mods"; mods.mkdir(parents=True)
    cache=args.reuse_inputs if args.reuse_inputs else home/"inputs"
    proof=home/"client-session-quiet"
    invoked=False; quiet=False
    canary=None
    try:
        kit=stage_helpers(args.kit,args.nbt,stage)
        downloader=runtime_reader(kit)
        pins=[downloader.HMC_PIN,next(p for p in downloader.pins() if p.name==MEK)]
        canonical={}
        for pin in pins:
            source=args.reuse_runtime/pin.name if args.reuse_runtime else home/pin.name
            if args.reuse_runtime:
                require(source.is_file() and source.stat().st_size==pin.exact_bytes and digest(source)==pin.digest,
                        "reused_runtime_digest")
            else:
                downloader.acquire(pin,source)
            canonical[pin.name]=source
        env={"HOME":str(home),"PATH":str(j21.parent)+":/usr/bin:/bin","JAVA_HOME":str(j21.parent.parent),
             "LANG":"C.UTF-8","GITHUB_ACTIONS":"true","CI":"true"}
        if not args.reuse_inputs:
            cache.mkdir()
            stage_log("locked_sdk_inputs",[sys.executable,"-B",str(args.product/"ci/prepare-sdk-inputs.py"),str(cache)],
                      home,env=env,timeout=600)
        subprocess.run(["git","clone","-q","--shared",str(args.product),str(home/"product")],check=True,timeout=45)
        frozen=home/"product"
        subprocess.run(["git","-C",str(frozen),"checkout","-q","--detach",committed],check=True,timeout=45)
        stage_log("candidate_sdk",[str(frozen/"check"),"all"],home,cwd=frozen,env=env|{"CRAFTAI_INPUTS":str(cache)},timeout=420)
        product=frozen/"build"/PRODUCT_JAR
        witness=build_witness(stage,cache,product,canonical[MEK],j21)
        for source in (cache/"game/mods"/MINEAI,canonical[MEK],product,witness):
            shutil.copyfile(source,mods/source.name)
        print("PASS candidate_stage .268 MineAI+Mekanism+CraftAI+P0 witness",flush=True)
        if args.stage_only:
            return
        with zipfile.ZipFile(witness) as z:
            require("craftai/qa/P0ProductRuntime.class" in z.namelist(),"product_runtime_missing")
        hmc=home/"hmc"; hmc.mkdir()
        (hmc/"config.properties").write_text(
            f"hmc.java.versions={j21.parent.parent}\nhmc.files.game={game}\nhmc.files.game-for-each-version=false\n"
            f"hmc.files.mc={cache/'mc'}\nhmc.files.mc-detect=false\nhmc.jline.enabled=false\nhmc.launcher.crash-report-watcher=true\n")
        (game/"options.txt").write_text("onboardAccessibility:false\npauseOnLostFocus:false\n")
        profile=cache/"mc/versions/neoforge-21.1.268/neoforge-21.1.268.json"
        read_profile(profile)
        env |= {"HMC_FILES_LOCATION":str(hmc),"LIBGL_ALWAYS_SOFTWARE":"1"}
        common=[str(j25),"-jar",str(canonical["headlessmc.jar"]),"launch"]
        stage_log("runtime_prefetch",common+["--dry-run","--target","version-file",str(profile)],home,env=env,timeout=480)
        require(set(p.name for p in mods.iterdir())=={MINEAI,MEK,PRODUCT_JAR,WITNESS},"unexpected_runtime_mod")
        nonce=secrets.token_hex(8)
        model=None
        world=None
        if args.real_model:
            from real_model_runner import ModelLane
            from world_model_runner import WorldLane
            world=WorldLane(home,game,args.world)
            model=ModelLane(game/"p0-model-lane",primary,world_records=world.records)
        mode="p0_real_model" if model else "p0_same_world"
        flags=f"-Djava.awt.headless=true -Xmx4G -Dcraftai.live.game={game} -Dcraftai.live.run={nonce} -Dcraftai.live.mode={mode}"
        if world:
            flags+=" -Dcraftai.live.world=native_world"
        launch=home/"launch.sh"
        command=["/usr/bin/xvfb-run","-a","-s","-screen 0 960x600x24 +extension GLX +render -noreset",
                 str(j25),"-Dhmc.xvfb.check=true",*common[1:],"--offline","--target","version-file","--jvm",flags,str(profile)]
        if model:
            from real_model_isolation import alive, envelope, external_canary, proved, release
            (hmc/"config.properties").write_text((hmc/"config.properties").read_text()
                 .replace(str(j21.parent.parent),"/jdk21").replace(str(home),"/work"))
            inside_hmc=[str(arg).replace(str(j25),"/jdk25/bin/java").replace(str(home),"/work")
                        for arg in command[4:]]
            from startup_diagnostics import xvfb_child
            xvfb_child(home/"launch-hmc-in-chroot.sh",inside_hmc)
            canary=external_canary(home.parent)
            keyless=envelope(home/"namespace-launch.sh",home,j21,j25,mode="game",canary=canary)
            script_for(launch,env,[str(keyless)])
        else:
            script_for(launch,env,command)
        sys.path.insert(0,str(kit))
        from client_session import proof_present
        from isolated_client_supervisor import run_client
        ln=game/"p0-client.private.log"
        invoked=True
        if model:model.start()
        if world:world.start()
        try:
            status=run_client(kit,launch,ln,proof) # dedicated child owns the game, not the host Node broker
        finally:
            if model:model.end()
            if world:world.end()
        quiet=proof_present(proof)
        host_state(ln,home)
        from startup_diagnostics import report as startup_report,emit_summary,bounded_log,game_failure,ordered_summary
        saved=False
        try:
            require(quiet and status=="normal","client_session_"+status)
            if world:
                require(world.error is None,"world_"+(world.error or "unknown"))
                require(len(world.records)==6,"world_tool_count")
            if model:
                require(proved(home) and alive(canary,home.parent),"p0_game_isolation_proof_missing")
                require(model.error is None,"primary_"+(model.error or "unknown"))
                require(model.started==6 and len(model.decisions)==6,"primary_model_attempts")
            from native_closeout import close_workshop
            bundle=game/"p0-native-bundle.json"
            report=close_workshop(kit,stage,game,nonce,bundle,proof)
            saved=True
            artifact(report,bundle,product,witness,args.report,committed,model,world,world_ref)
        finally:
            if model:
                native_proof=(bounded_log(home/"native-isolation-ok",root=home) ==
                              "mount-pid-net-ipc-uts-chroot-nonroot-noenv\n")
                summary=startup_report((ln,home/"p0-xvfb.private.log",game/"logs/latest.log",
                                       game/"logs/debug.log",hmc/"logs/latest.log"),
                    session=status,actual_isolation=native_proof and alive(canary,home.parent),root=home,
                    external_canary=alive(canary,home.parent),model_attempts=model.started,
                    model_accepted=len(model.decisions),world_calls=len(world.records) if world else 0,
                    save_verified=saved)
                emit_summary(summary)
                if sys.exc_info()[0] is not None and not args.report.exists():
                    payload=json.dumps({"result":"failed","tested_commit":committed,"startup":summary,
                                       "game_failure":game_failure(home,game/"p0-game-failure.json"),
                                       "model_actions":ordered_summary(model.decisions,"model"),
                                       "world_actions":ordered_summary(world.records if world else [],"world"),
                                       "model_sequence_rejected":model.error=="previous_world_receipt_missing"},
                                      ensure_ascii=False,sort_keys=True,indent=2)
                    if len(payload)<=8192:
                        with args.report.open("x") as out:
                            out.write(payload+"\n")
        print("PASS native_p0_shared_save_closeout",flush=True)
    finally:
        if not invoked or quiet:
            if canary is not None:
                release(canary,home.parent)
            shutil.rmtree(home)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("product","kit","nbt","report","tmp"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--stage-only",action="store_true")
    parser.add_argument("--real-model",action="store_true")
    parser.add_argument("--isolation-preflight",action="store_true")
    parser.add_argument("--world",type=Path)
    parser.add_argument("--reuse-inputs",type=Path)
    parser.add_argument("--reuse-runtime",type=Path)
    args=parser.parse_args()
    if not args.stage_only and (args.reuse_inputs or args.reuse_runtime):
        parser.error("existing input paths are for --stage-only")
    try:
        run(args)
    except (ValueError, KeyError, IndexError, OSError, subprocess.SubprocessError) as exc:
        code = str(exc)
        print("FAIL p0 "+(code if re.fullmatch(r"[a-zA-Z_0-9. -]{1,90}",code) else type(exc).__name__),file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
