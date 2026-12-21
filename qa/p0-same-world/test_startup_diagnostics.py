from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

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

    def test_keyless_preflight_uses_xvfb_and_both_java_probes_but_not_minecraft(self):
        import ast
        from unittest.mock import patch
        path=Path(__file__).with_name("real_model_inside.py")
        # Replace actual namespace file IO in this unit; verify the exact command can only probe.
        tree=ast.parse(path.read_text())
        fun=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="enter")
        branch=next(node for node in fun.body if isinstance(node,ast.If) and
                    ast.unparse(node.test)=="mode == 'preflight'")
        scope={}
        ast.fix_missing_locations(module:=ast.Module(body=[
            ast.FunctionDef(name="preflight",args=ast.arguments(posonlyargs=[],args=[],kwonlyargs=[],kw_defaults=[],defaults=[]),
                            body=branch.body,decorator_list=[])
        ],type_ignores=[]))
        import subprocess
        scope["subprocess"]=subprocess
        exec(compile(module,"<preflight fixture>","exec"),scope)
        with patch("subprocess.run") as run:
            scope["preflight"]()
        cmd=run.call_args.args[0]
        self.assertEqual(cmd[0],"/usr/bin/xvfb-run")
        self.assertIn("/jdk21/bin/java -version",cmd[-1])
        self.assertIn("/jdk25/bin/java -version",cmd[-1])
        self.assertNotIn("headlessmc",cmd[-1])
        self.assertTrue(run.call_args.kwargs["check"])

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
