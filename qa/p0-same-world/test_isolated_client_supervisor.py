"""Use real short-lived processes and the unmodified locked client supervisor."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import shutil
import subprocess
import sys
import unittest

from isolated_client_supervisor import run_client

KIT=os.environ.get("CRAFTAI_TEST_KIT")
NODE=shutil.which("node")
TEST_PARENT="""
import subprocess,sys
from pathlib import Path
kit,launcher,console,proof,node=sys.argv[1:]
sys.path.insert(0,kit)
from client_session import run
sibling=None if node=="none" else subprocess.Popen([node,"-e","setInterval(()=>{}, 1000)"])
try:
    value=run((launcher,),Path(console),Path(proof),lock_fd=None,budget=.16,exit_grace=.06,term_grace=.10,kill_bound=.12)
    print(value)
    if sibling is not None:
        print("live_node="+str(sibling.poll() is None))
finally:
    if sibling is not None:
        sibling.terminate()
        sibling.wait(timeout=2)
"""


@unittest.skipUnless(KIT and NODE,"exact game supervisor kit and Node not staged")
class IsolatedClientSupervisor(unittest.TestCase):
    def setUp(self):
        self.kit=(Path(KIT)/"qa/workshop-268-live").resolve()
        self.assertTrue((self.kit/"client_session.py").is_file())

    def test_real_live_node_only_breaks_the_old_shared_supervisor(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            old=root/"old-quiet"
            before=subprocess.run([sys.executable,"-IB","-c",TEST_PARENT,str(self.kit),"/usr/bin/true",
                                   str(root/"old.log"),str(old),NODE],capture_output=True,text=True,check=True,timeout=5)
            self.assertEqual(before.stdout.splitlines(),["session_unverified","live_node=True"])
            self.assertFalse(old.exists())
            sibling=subprocess.Popen([NODE,"-e","setInterval(()=>{}, 1000)"])
            try:
                proof=root/"child-quiet"
                self.assertEqual(run_client(self.kit,Path("/usr/bin/true"),root/"child.log",proof),"normal")
                self.assertEqual(proof.read_bytes(),b"client_session_quiet\n")
                self.assertIsNone(sibling.poll())
            finally:
                sibling.terminate()
                sibling.wait(timeout=2)

    def test_actual_escaped_game_descendant_still_prevents_a_quiet_proof(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            launcher=root/"leave-game-child"
            launcher.write_text("#!"+sys.executable+"\nimport subprocess\nsubprocess.Popen(['/usr/bin/sleep', '.9'],start_new_session=True)\n")
            launcher.chmod(0o700)
            proof=root/"escaped-quiet"
            result=subprocess.run([sys.executable,"-IB","-c",TEST_PARENT,str(self.kit),str(launcher),
                                   str(root/"escaped.log"),str(proof),"none"],capture_output=True,text=True,check=True,timeout=5)
            self.assertEqual(result.stdout.splitlines(),["session_unverified"])
            self.assertFalse(proof.exists())
