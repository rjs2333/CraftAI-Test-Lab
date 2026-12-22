#!/usr/bin/env python3
"""Run one .268 thin live scene, or build it without starting the game or model."""
import argparse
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

HERE=Path(__file__).resolve().parent
P0=HERE.parent/"p0-same-world"
sys.path.insert(0,str(P0))
spec=importlib.util.spec_from_file_location("p0_run",P0/"run-github.py")
p0=importlib.util.module_from_spec(spec)
spec.loader.exec_module(p0)
from blind_score import TRUTH, require
from stage_fixture import fixture
from real_model_isolation import alive,envelope,external_canary,proved,release
from isolated_client_supervisor import run_client
from startup_diagnostics import xvfb_child

REPO="rjs2333/CraftAI-Test-Lab"
WORKFLOW=REPO+"/.github/workflows/craftai-p0-real-model-same-world.yml@refs/heads/main"
ATO="alltheores-3.2.0_neoforge_1.21.1.jar"
ATO_SIZE=1645297
MODE="official_recipe_slice_not_full_packs"


def caps(memory=False):
    return dict(GITHUB_ACTIONS="true",RUNNER_ENVIRONMENT="github-hosted",GITHUB_REPOSITORY=REPO,
                GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_RUN_ATTEMPT="1",GITHUB_REF="refs/heads/main",
                GITHUB_WORKFLOW_REF=WORKFLOW,GITHUB_JOB="cross_pack",LIVE_APPROVAL="success",
                P0_ISOLATION_PREFLIGHT="success",P0_PRIMARY_ATTEMPT_CAP="14" if memory else "7")


def runtime_inputs(downloader, target):
    pins=[downloader.HMC_PIN,next(p for p in downloader.pins() if p.name==p0.MEK)]
    if target:
        a=TRUTH["target"]["alltheores"];cf=a["file"];project=a["project"]
        pins.append(downloader.Pin("cross_ato",ATO,ATO_SIZE,a["sha256"],(
            downloader.Source("curse_file",f"https://{downloader.CF}/files/{cf//1000}/{cf%1000}/{ATO}",frozenset({downloader.CF})),
            downloader.Source("cursemaven_exact",
                f"https://{downloader.CURSE}/curse/maven/ato-{project}/{cf}/ato-{project}-{cf}.jar",frozenset({downloader.CURSE})),
        )))
    return pins


def run(args):
    primary={k:v for k,v in p0.detach_primary_environment().items() if v is not None}
    memory=args.variant=="memory"
    scripted=args.scripted
    if scripted:
        require(memory and not primary and not args.stage_only,"cross_keyless_memory_rehearsal_only")
    elif not args.stage_only:
        require(os.getenv("RUNNER_DEBUG")!="1" and all(os.getenv(k)==v for k,v in caps(memory).items()),"cross_protected_main_required")
    j21=Path(os.environ["JAVA_HOME_21_X64"])/"bin/java"
    j25=j21 if args.stage_only else Path(os.environ["JAVA_HOME_25_X64"])/"bin/java"
    require(j21.is_file() and j25.is_file(),"cross_jdk")
    require(not args.report.exists() and not args.report.is_symlink(),"cross_report_exists")
    ref=(P0/"product-ref.txt").read_text().strip()
    p0.exact_ref(args.product,ref);p0.exact_ref(args.kit,p0.KIT_COMMIT);p0.exact_ref(args.nbt,p0.NBT_COMMIT)
    home=Path(tempfile.mkdtemp(prefix="craftai-cross-pack.",dir=args.tmp)).resolve()
    stage=home/"stage"; stage.mkdir()
    game=stage/"game";mods=game/"mods";mods.mkdir(parents=True)
    cache=args.reuse_inputs if args.reuse_inputs else home/"inputs"
    proof=home/"client-session-quiet"
    canary=model=None
    target=args.variant!="base"
    invoked=False
    quiet=False
    try:
        kit=p0.stage_helpers(args.kit,args.nbt,stage)
        sys.path.insert(0,str(kit))
        reader=p0.runtime_reader(kit)
        installed={}
        for pin in runtime_inputs(reader,target):
            dst=(args.reuse_runtime/pin.name) if args.reuse_runtime else home/pin.name
            if args.reuse_runtime:
                require(dst.is_file() and dst.stat().st_size==pin.exact_bytes and p0.digest(dst)==pin.digest,
                        "cross_runtime_digest")
            else:
                reader.acquire(pin,dst)
            installed[pin.name]=dst
        env={"HOME":str(home),"PATH":str(j21.parent)+":/usr/bin:/bin","JAVA_HOME":str(j21.parent.parent),
             "LANG":"C.UTF-8","GITHUB_ACTIONS":"true","CI":"true"}
        if not args.reuse_inputs:
            cache.mkdir()
            p0.stage_log("cross_locked_sdk",[sys.executable,"-B",str(args.product/"ci/prepare-sdk-inputs.py"),str(cache)],
                         home,env=env,timeout=600)
        frozen=home/"product"
        subprocess.run(["git","clone","--no-tags","--shared","-q",str(args.product),str(frozen)],timeout=45,check=True)
        subprocess.run(["git","-C",str(frozen),"checkout","--detach","-q",ref],timeout=45,check=True)
        p0.stage_log("cross_product_sdk",[str(frozen/"check"),"all"],home,cwd=frozen,
                     env=env|{"CRAFTAI_INPUTS":str(cache)},timeout=420)
        product=frozen/"build"/p0.PRODUCT_JAR
        witness=p0.build_witness(stage,cache,product,installed[p0.MEK],j21)
        inputs=[cache/"game/mods"/p0.MINEAI,installed[p0.MEK],product,witness]
        if target:inputs.append(installed[ATO])
        for path in inputs:shutil.copyfile(path,mods/path.name)
        fixture(game,"target" if memory else args.variant,args.recheck_source,memory=memory)
        print(f"PASS cross_pack_thin_stage_{args.variant}",flush=True)
        if args.stage_only:return

        from provider_lane import Lane
        from memory_provider import MemoryLane
        model=MemoryLane(home,game,primary,scripted=scripted) if memory else Lane(home,game,primary)
        primary.clear()
        hmc=home/"hmc"; hmc.mkdir()
        cfg=f"hmc.java.versions={j21.parent.parent}\nhmc.files.game={game}\nhmc.files.game-for-each-version=false\n" \
            f"hmc.files.mc={cache/'mc'}\nhmc.files.mc-detect=false\nhmc.jline.enabled=false\nhmc.launcher.crash-report-watcher=true\n"
        (hmc/"config.properties").write_text(cfg)
        (game/"options.txt").write_text("onboardAccessibility:false\npauseOnLostFocus:false\n")
        profile=cache/"mc/versions/neoforge-21.1.268/neoforge-21.1.268.json"
        p0.read_profile(profile)
        env |= {"HMC_FILES_LOCATION":str(hmc),"LIBGL_ALWAYS_SOFTWARE":"1"}
        launcher=[str(j25),"-jar",str(installed["headlessmc.jar"]),"launch"]
        p0.stage_log("cross_runtime_prefetch",launcher+["--dry-run","--target","version-file",str(profile)],home,env=env,timeout=480)
        nonce=secrets.token_hex(8)
        flags=f"-Djava.awt.headless=true -Xmx4G -Dcraftai.live.game={game} -Dcraftai.live.run={nonce} -Dcraftai.live.mode=cross_pack_thin"
        launch=home/"launch.sh"
        command=[str(j25),"-Dhmc.xvfb.check=true",*launcher[1:],"--offline","--target","version-file","--jvm",flags,str(profile)]
        (hmc/"config.properties").write_text(cfg.replace(str(j21.parent.parent),"/jdk21").replace(str(home),"/work"))
        inside=[arg.replace(str(j25),"/jdk25/bin/java").replace(str(home),"/work") for arg in command]
        xvfb_child(home/"launch-hmc-in-chroot.sh",inside)
        canary=external_canary(home.parent)
        keyless=envelope(home/"namespace-launch.sh",home,j21,j25,mode="game",canary=canary)
        p0.script_for(launch,env,[str(keyless)])
        from client_session import proof_present
        from close_thin import close
        log=game/"p0-client.private.log"
        model.start()
        invoked=True
        try:
            status=run_client(kit,launch,log,proof)
        finally:
            model.end()
            quiet=proof_present(proof)
        p0.host_state(log,home)
        if memory and model.error:
            raise ValueError(model.error)
        require(quiet and status=="normal","cross_client_"+status)
        require(proved(home) and alive(canary,home.parent),"cross_model_boundary")
        require(model.error is None,model.error)
        if memory:
            from memory_close import close as close_memory
            require(model.fresh_sessions==4,"cross_memory_four_fresh_contexts")
            result=close_memory(kit,stage,game,nonce,proof,model.calls,model.attempts,scripted=scripted,
                                protocol_corrections=model.protocol_corrections)
            with args.report.open("x") as out:
                json.dump(result|{"provider_identity_verified":not scripted,"product_digest":p0.digest(product),
                    "witness_digest":p0.digest(witness)},out,ensure_ascii=False,indent=2);out.write("\n")
            if not scripted:
                require(result["self_authored_recipe_reused_twice"] and result["same_id_change_corrected_after_stale_note"],
                        "cross_memory_learning_not_verified")
            return
        result=close(kit,stage,game,nonce,proof,args.variant,model.calls,model.attempts)
        result={k:result[k] for k in ("leg","learned","production","first_choice_matched","lookup_calls",
                 "native_probes","all_tool_calls","model_http_attempts","produced","raw_remaining")}
        with args.report.open("x") as out:
            json.dump(result|{"scope":MODE,"game_exit_clean":True,"save_verified":True,
                "provider_identity_verified":True,"product_digest":p0.digest(product),"witness_digest":p0.digest(witness)},
                out,ensure_ascii=False,indent=2);out.write("\n")
        require(result["learned"],"cross_produced_without_current_recipe_evidence")
    except (ValueError,KeyError,IndexError,TypeError,OSError,subprocess.SubprocessError) as err:
        if memory and not args.stage_only and model is not None and not args.report.exists():
            code=str(err)
            code=code if re.fullmatch(r"[a-zA-Z0-9_]{1,90}",code) else type(err).__name__
            with args.report.open("x") as out:
                json.dump({"scope":"scripted_native_rehearsal" if scripted else "same_save_true_model_recipe_memory",
                    "result":"unverified","reason":code,"normal_shutdown":quiet,
                    "save_verified":False,"model_http_attempts":model.attempts,
                    "protocol_correction_http_attempts":model.protocol_corrections,
                    "fresh_contexts_started":model.fresh_sessions,"accepted_tool_decisions":len(model.calls)},out)
                out.write("\n")
        raise
    finally:
        if not invoked or quiet:
            if canary is not None:release(canary,home.parent)
            shutil.rmtree(home)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("product","kit","nbt","report","tmp"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--variant",choices=["base","target","memory"],required=True)
    p.add_argument("--scripted",action="store_true",help="native physical rehearsal without provider credentials or model")
    p.add_argument("--stage-only",action="store_true")
    for name in ("reuse-inputs","reuse-runtime","recheck-source"):p.add_argument("--"+name,type=Path)
    a=p.parse_args()
    if not (a.stage_only or a.scripted) and (a.reuse_inputs or a.reuse_runtime or a.recheck_source):
        p.error("cached inputs are keyless only")
    if a.scripted and a.reuse_inputs:
        p.error("a native run requires a fresh writable runtime, not a shared SDK cache")
    try:
        run(a)
    except (ValueError,KeyError,IndexError,TypeError,OSError,subprocess.SubprocessError) as err:
        message=str(err)
        code=message if re.fullmatch(r"[a-zA-Z0-9_]{1,90}",message) else type(err).__name__
        if not a.stage_only and not a.report.exists():
            with a.report.open("x") as out:
                json.dump({"scope":("scripted_native_rehearsal" if a.scripted else "same_save_true_model_recipe_memory")
                    if a.variant=="memory" else MODE,"result":"unverified","variant":a.variant,"reason":code},out);out.write("\n")
        print("FAIL cross_pack "+code,file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
