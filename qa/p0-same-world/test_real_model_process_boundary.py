"""Offline controls for the outer controller. No sudo, game, provider, or secret values."""
import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from unittest import TestCase, mock

from real_model_isolation import PROOF, alive, envelope, external_canary, release

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("p0_protected_runner", HERE / "run-github.py")
RUNNER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNNER)


class ModelProcessBoundary(TestCase):
    def test_primary_values_are_removed_before_first_inherited_child(self):
        dummy = {key: "synthetic-primary-" + key.lower() for key in RUNNER.PRIMARY_ENV}
        with mock.patch.dict(os.environ, dummy, clear=False):
            staged = RUNNER.detach_primary_environment()
            self.assertEqual(staged, dummy)
            self.assertTrue(all(name not in os.environ for name in dummy))
            # This child deliberately inherits the default environment, like the first launcher wrapper.
            name_args = repr(tuple(dummy))
            subprocess.run(
                [sys.executable, "-IB", "-c",
                 "import os; assert not any(k in os.environ for k in " + name_args + ")"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.assertEqual(RUNNER.detach_primary_environment(), dict.fromkeys(dummy))

    def test_external_canary_is_alive_outside_game_after_script_creation(self):
        with tempfile.TemporaryDirectory() as d:
            parent = Path(d).resolve()
            home = parent/"work"
            home.mkdir()
            c = external_canary(parent)
            try:
                binary = Path(sys.executable).resolve()
                script = envelope(home/"launch.sh", home, binary, binary, mode="game", canary=c)
                argv = shlex.split(script.read_text().splitlines()[1])
                self.assertEqual(Path(argv[-1]), c.path)
                self.assertEqual(c.path.parent, home.parent)
                self.assertFalse(c.path.is_relative_to(home))
                self.assertTrue(alive(c, parent))
            finally:
                release(c,parent)
            self.assertFalse(c.path.exists())

    def test_preflight_checks_live_external_canary_both_before_and_after_child(self):
        with tempfile.TemporaryDirectory() as d:
            parent = Path(d).resolve()
            home = parent/"work"
            home.mkdir()
            c = external_canary(parent)
            binary = Path(sys.executable).resolve()
            def fake_run(argv, **kw):
                self.assertTrue(alive(c,parent))
                self.assertEqual(Path(shlex.split(Path(argv[0]).read_text().splitlines()[1])[-1]),c.path)
                (home/"native-isolation-ok").write_bytes(PROOF)
                c.path.unlink()
            with mock.patch("real_model_isolation.subprocess.run",side_effect=fake_run):
                with self.assertRaisesRegex(ValueError,"p0_isolation_proof_missing"):
                    envelope(home/"launch.sh",home,binary,binary,mode="preflight",canary=c)

    def test_deleted_external_marker_cannot_be_used_to_construct_game_namespace(self):
        with tempfile.TemporaryDirectory() as d:
            parent = Path(d).resolve()
            home = parent/"work"
            home.mkdir()
            c = external_canary(parent)
            c.path.unlink()
            binary = Path(sys.executable).resolve()
            with self.assertRaisesRegex(ValueError,"p0_external_canary_missing"):
                envelope(home/"launch.sh",home,binary,binary,mode="game",canary=c)
            self.assertFalse((home/"launch.sh").exists())
