from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from hashlib import sha256
import subprocess
import trusted as t


class Control(TestCase):
    def test_git_proves_tree_before_checkout_and_refuses_wrong_sha_tree_or_bytes(self):
        with TemporaryDirectory() as d:
            p=Path(d)
            def g(*args):
                return subprocess.check_output(["git",*args],cwd=p).decode().strip()
            g("init","-q");g("config","user.name","synthetic");g("config","user.email","test@example.invalid")
            src=p/"可信.py";src.write_text("synthetic control\n")
            (p/".gitignore").write_text("*.hidden\n")
            g("add",".");g("commit","-qm","keyless local")
            commit,tree=g("rev-parse","HEAD"),g("rev-parse","HEAD^{tree}")
            with mock.patch.multiple(t,GAME_SHA=commit,GAME_TREE=tree,BOOT={}):
                t.verify_game(p,commit)
                for wrong in ["f"*40,"1"*40,tree]:
                    with self.assertRaises(ValueError):t.verify_game(p,wrong)
                with mock.patch.object(t,"GAME_TREE","d"*40),self.assertRaises(ValueError):t.verify_objects(p,commit)
                src.write_text("changed\n")
                with self.assertRaises(ValueError):t.verify_game(p,commit)
                g("restore","可信.py")
                bad=p/"injected.hidden";bad.write_text("not tracked, ignored by git")
                with self.assertRaises(ValueError):t.verify_game(p,commit)
                bad.unlink()
                src.unlink();src.symlink_to(".gitignore")
                with self.assertRaises(ValueError):t.verify_game(p,commit)

    def test_configured_protected_https_route_without_extra_pin_or_network(self):
        fixture={"APPROVED_PRIMARY_URL":"https://approved.invalid/v1","APPROVED_PRIMARY_MODEL":"fixture-model"}
        with mock.patch("socket.socket",side_effect=AssertionError("network forbidden")):
            t.selected_route(fixture)
            t.selected_route(fixture|{"APPROVED_PRIMARY_URL":"https://approved.invalid:443/v1/chat/completions"})
            # This lane validates the configured HTTPS destination, not a separate historical fingerprint.
            t.selected_route(fixture|{"APPROVED_PRIMARY_URL":"https://configured.invalid/v1"})
            for bad in ({"APPROVED_PRIMARY_URL":"https://approved.invalid/v1?redirect=x"},
                        {"APPROVED_PRIMARY_URL":"https://approved.invalid/v1#x"},
                        {"APPROVED_PRIMARY_URL":"http://approved.invalid/v1"},
                        {"APPROVED_PRIMARY_URL":"https://approved.invalid:444/v1"},
                        {"APPROVED_PRIMARY_URL":"https://someone@approved.invalid/v1"},
                        {"APPROVED_PRIMARY_URL":"https://approved.invalid/v1/../"},
                        {"APPROVED_PRIMARY_URL":"https://127.0.0.1/v1"},
                        {"APPROVED_PRIMARY_URL":""},
                        {"APPROVED_PRIMARY_MODEL":"contains a space"},{"APPROVED_PRIMARY_MODEL":""}):
                with self.subTest(keys=tuple(bad)), self.assertRaises(ValueError):
                    t.selected_route(fixture|bad)

    def test_unreviewed_input_cannot_reach_fetch_or_script(self):
        with mock.patch.object(t,"git",side_effect=AssertionError("Git must remain unused")):
            with self.assertRaises(ValueError):t.launch("stage","f"*40)


    def test_staged_material_must_match_before_credentials(self):
        with TemporaryDirectory() as d:
            base=Path(d);repo=base/"src";repo.mkdir()
            plan=base/"plan";plan.mkdir(); nonce="a"*16
            home=plan/"work"/("single-native-isolation-r1."+nonce[:8])
            for name in ("game/mods","inputs/mc","hmc"):
                (home/name).mkdir(parents=True)
            for name in ("envelope/source/qa/group","fence"):
                (plan/name).mkdir(parents=True)
            (plan/"keyless-plan").write_text(nonce+" "+t.GAME_SHA+"\n")
            jar=b"reviewed synthetic jar"
            loader=b"reviewed synthetic launcher"
            seed=b"reviewed synthetic version"
            write=lambda f,x:f.write_bytes(x)
            write(home/"game/mods/only.jar",jar)
            write(home/"headlessmc.jar",loader)
            write(home/"inputs/mc/profile.json",seed)
            write(home/"game/options.txt",b"onboardAccessibility:false\npauseOnLostFocus:false\n")
            cfg=("hmc.java.versions=/jdk21\n"+f"hmc.files.game=/work/{home.name}/game\n"
                 +"hmc.files.game-for-each-version=false\n"+f"hmc.files.mc=/work/{home.name}/inputs/mc\n"
                 +"hmc.files.mc-detect=false\nhmc.jline.enabled=false\nhmc.launcher.crash-report-watcher=true\n")
            (home/"hmc/config.properties").write_text(cfg)
            (repo/"qa/group").mkdir(parents=True)
            content=b"synthetic audited entry"
            write(repo/"qa/group/boot.py",content)
            write(plan/"envelope/source/qa/group/boot.py",content)
            entries=[]
            for i in range(17):
                name=f"pin{i}"
                write(home/"inputs"/name,name.encode())
                entries.append(sha256(name.encode()).hexdigest()+"  "+name)
            (repo/"dependencies.sha256").write_text("\n".join(entries)+"\n")
            with mock.patch.multiple(t,JARS={"only.jar":sha256(jar).hexdigest()},HMC=sha256(loader).hexdigest(),
                STOCK={"profile.json":sha256(seed).hexdigest()},COPY={"group":("boot.py",)}):
                t.verify_materials(repo,plan)
                for file in (home/"game/mods/only.jar",home/"hmc/config.properties",home/"inputs/mc/profile.json",
                             plan/"envelope/source/qa/group/boot.py"):
                    old=file.read_bytes()
                    write(file,old+b"x")
                    with self.assertRaises(ValueError):t.verify_materials(repo,plan)
                    write(file,old)
                write(plan/"fence/first.claimed",b"existing claim")
                with self.assertRaises(ValueError):t.verify_materials(repo,plan)
