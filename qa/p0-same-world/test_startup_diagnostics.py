from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch

import real_model_inside as launcher

from startup_diagnostics import bounded_log,report,xvfb_child


class StartupDiagnostic(unittest.TestCase):
    def test_only_fixed_labels_leave_private_logs(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            log=root/"console"
            log.write_text("PRIVATE foo Authorization Bearer example-secret\n"
                           "P0_LAUNCH namespace_game_ready\nP0_LAUNCH xvfb_child_entered\n"
                           "P0_LAUNCH java25_probe_failed\nP0_HOST open_world\n"
                           "P0_LAUNCH native_dirs_in_private_hmc\n"
                           "Other message containing /private/path: Failed to map segment from shared object\n"
                           "P0_LAUNCH random-nonsummary\n")
            alias=root/"not-a-log";alias.symlink_to(log)
            result=report((alias,log),session="timed_out",actual_isolation=True,
                          model_attempts=0,model_accepted=0,world_calls=0,save_verified=False)
            self.assertEqual(result["phases"],["namespace_game_ready","xvfb_child_entered","open_world"])
            self.assertEqual(result["java_probe_failure"],["java25_probe_failed"])
            self.assertEqual(result["runtime_error_signals"],["native_elf_mapping"])
            self.assertEqual(result["model_http_attempts"],0)
            self.assertIs(result["native_dirs_in_private_hmc"],True)
            self.assertNotIn("PRIVATE",repr(result))
            self.assertNotIn("example-secret",repr(result))
            self.assertNotIn("/private/path",repr(result))

    def test_bounded_log_does_not_follow_any_parent_symlink(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            outside=root/"outside";outside.mkdir()
            (outside/"latest.log").write_text("P0_HOST open_world")
            home=root/"home";home.mkdir()
            (home/"logs").symlink_to(outside,target_is_directory=True)
            self.assertEqual(bounded_log(home/"logs/latest.log",root=home),"")
            self.assertEqual(bounded_log(outside/"latest.log",root=home),"")
            self.assertEqual(bounded_log(outside/"latest.log",root=root),"P0_HOST open_world")

    def test_existing_host_forwarder_does_not_echo_an_exception_token(self):
        import contextlib
        import importlib.util
        import io
        entry=Path(__file__).with_name("run-github.py")
        spec=importlib.util.spec_from_file_location("qa_actual_host_state",entry)
        runner=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        with TemporaryDirectory() as d:
            home=Path(d)
            console=home/"console"
            console.write_text("P0_HOST failed_client\n"
                               "P0_HOST failed_server syntheticPrivateToken123\n"
                               "[minecraft] P0_HOST open_world\n")
            clean=io.StringIO()
            with contextlib.redirect_stdout(clean):
                runner.host_state(console,home)
            self.assertEqual(clean.getvalue().splitlines(),
                             ["P0_HOST failed_client","P0_HOST open_world"])

    def test_real_and_keyless_modes_share_the_unprivileged_display_launcher(self):
        gate=Mock()
        stat=Mock()
        stat.read_text.return_value = "CapEff:\t0000000000000000\nNoNewPrivs:\t1"
        route=Mock()
        route.read_text.return_value = ""
        def fake_path(value,*rest):
            if value=="/proc/self/status": return stat
            if value=="/proc/net/route": return route
            return Mock(**{"exists.return_value":False})
        class MockWork:
            def __truediv__(self,name):
                return Mock(**{"is_file.return_value":True})
        work=MockWork()
        with patch.object(launcher, "GATE",gate), patch.object(launcher,"WORK",work), \
             patch.object(launcher,"Path",side_effect=fake_path), \
             patch.object(launcher.os,"getuid",return_value=1001), \
             patch.object(launcher.os,"getpid",return_value=1), \
             patch.object(launcher.os,"readlink",return_value="isolated"), \
             patch.object(launcher,"run_display",return_value=0) as run:
            self.assertEqual(launcher.enter("preflight","a,b,c,d,e","5","/hidden"),0)
            self.assertEqual(launcher.enter("game","a,b,c,d,e","5","/hidden"),0)
        probe,game=run.call_args_list
        self.assertEqual(probe.args[0],("/usr/bin/true",))
        self.assertEqual(probe.kwargs,{"post_ready_timeout":4})
        self.assertEqual(game.args[0][0],"/bin/bash")
        self.assertEqual(game.kwargs,{})

    def test_keyless_noop_requires_the_actual_display_child_checks(self):
        # Substitute only the X server readiness handoff; execute the real Bash
        # child path and the actual one-shot Unix binary, never Java or a game.
        with TemporaryDirectory() as d:
            root=Path(d)
            auth=root/"xauthority"
            auth.write_text("synthetic")
            popen=launcher.subprocess.Popen
            for display,authority,want in ((":501",auth,0),("",auth,1),(":501",root/"missing",1)):
                def run_child(cmd,**kw):
                    child=list(cmd[cmd.index("/bin/bash"):])
                    self.assertEqual(child[-1],"/usr/bin/true")
                    return popen(child,cwd=root,stdin=launcher.subprocess.DEVNULL,
                                 env={**kw["env"],"DISPLAY":display,"XAUTHORITY":str(authority)})
                with patch.object(launcher.subprocess,"Popen",side_effect=run_child), \
                     patch.object(launcher,"marker") as progress:
                    self.assertEqual(launcher.run_display(launcher.DISPLAY_ONLY,budget=1,post_ready_timeout=1),want)
                self.assertEqual([c.args[0] for c in progress.call_args_list],
                                 ["display_supervisor_started"] + ([] if want==0 else ["xvfb_exited_before_ready"]))

    def test_xvfb_subprocess_uses_private_display_and_propagates_real_child_status(self):
        child=Mock()
        child.wait.return_value=42
        child.poll.return_value=42
        def popen(cmd,**kw):
            self.assertEqual(cmd[:2],("/usr/bin/xvfb-run","-a"))
            self.assertIn("-nolisten tcp",cmd[3])
            self.assertEqual(cmd[-2:],("/bin/bash","/work/launch-hmc-in-chroot.sh"))
            self.assertEqual(kw,{"cwd":launcher.WORK,"env":launcher.DISPLAY_ENV,
                                 "stdin":launcher.subprocess.DEVNULL})
            self.assertNotIn("DISPLAY",kw["env"])
            self.assertNotIn("XAUTHORITY",kw["env"])
            self.assertNotIn("APPROVED_PRIMARY_KEY",kw["env"])
            Path(cmd[-3]).touch()
            return child
        with patch.object(launcher.subprocess,"Popen",side_effect=popen):
            self.assertEqual(launcher.run_display(("/bin/bash","/work/launch-hmc-in-chroot.sh")),42)
        child.wait.assert_called_once_with(timeout=None)
        child.kill.assert_not_called()

    def test_startup_deadline_stops_the_owned_wrapper_without_running_the_game(self):
        child=Mock()
        child.poll.return_value=None
        with patch.object(launcher.subprocess,"Popen",return_value=child), \
             patch.object(launcher,"marker") as line:
            self.assertEqual(launcher.run_display(("must-not-execute",),budget=0),64)
        self.assertEqual([c.args[0] for c in line.call_args_list],
                         ["display_supervisor_started","xvfb_ready_timeout"])
        child.kill.assert_called_once_with()
        child.wait.assert_called_once_with()

    def test_startup_rejection_is_distinct_from_launch_timeout_and_safe_to_forward(self):
        child=Mock()
        child.poll.return_value=3
        with patch.object(launcher.subprocess,"Popen",return_value=child), \
             patch.object(launcher,"marker") as line:
            self.assertEqual(launcher.run_display(("must-not-execute",),budget=0),3)
        self.assertEqual(line.call_args.args,("xvfb_exited_before_ready",))
        child.kill.assert_not_called()
        with TemporaryDirectory() as d:
            p=Path(d)/"x"
            p.write_text("P0_LAUNCH xvfb_exited_before_ready\nxauth: error /private/path\n")
            result=report((p,),session="adapter_failed",actual_isolation=True,model_attempts=0,
                          model_accepted=0,world_calls=0,save_verified=False)
            self.assertEqual(result["display_startup_failure"],["xvfb_exited_before_ready"])
            self.assertEqual(result["runtime_error_signals"],["xvfb_auth"])
            self.assertNotIn("/private/path",str(result))

    def test_failed_world_evidence_only_retains_known_counts_and_enum_strings(self):
        import json
        from startup_diagnostics import game_failure,ordered_summary
        with TemporaryDirectory() as d:
            root=Path(d)
            path=root/"failure"
            good={"side":"server","stage":"AWAIT_ACTION","assertion":"fresh_input_not_observed",
                  "requested_action":"FEED_FRESH","verified_actions":["TAKE_READY","DEPOSIT"],
                  "chest_total":6,"companion_stock":0}
            path.write_text(json.dumps(good))
            self.assertEqual(game_failure(root,path),good)
            for key,value in (("assertion","raw-remote-token"),("stage",["arbitrary"]),
                              ("chest_total",True),("verified_actions",["DEPOSIT"]),
                              ("requested_action","NONE")):
                path.write_text(json.dumps({**good,key:value}))
                self.assertIsNone(game_failure(root,path))
            self.assertEqual(ordered_summary([
                {"action":"start","world_receipt":{"accepted_balance":2,"private":"key"}},
                {"action":"take","native_callback":"PRIVATE","world_receipt":{"native_quantity":2,"native_state":"taken"}}
            ],"world"),[{"action":"start","chest_total_on_accept":2},
                         {"action":"take","native_state":"taken","native_quantity":2}])

    def test_deep_or_overlong_failed_game_report_cannot_hide_the_original_failure(self):
        from startup_diagnostics import game_failure
        with TemporaryDirectory() as d:
            root=Path(d)
            path=root/"failure"
            for depth in (1_750,6_000):
                path.write_text("["*depth+"null"+"]"*depth)
                self.assertIsNone(game_failure(root,path))

    def test_nested_launcher_preserves_xvfb_environment_and_original_arguments(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"x"
            xvfb_child(p,["/jdk25/bin/java","-Dhmc.xvfb.check=true","-jar","/work/headlessmc.jar",
                          "launch","--offline","--jvm","-Xmx4G -Dmode=p0"])
            text=p.read_text()
            self.assertIn("/jdk21/bin/java -version",text)
            self.assertIn("/jdk25/bin/java -version",text)
            self.assertIn("-Dhmc.xvfb.check=true -jar /work/headlessmc.jar launch --offline --jvm '-Xmx4G -Dmode=p0'",text)
            self.assertNotIn("env -i",text)


if __name__=="__main__":
    unittest.main()
