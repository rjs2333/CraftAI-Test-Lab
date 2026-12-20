from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
from unittest import mock
from zipfile import ZipFile
import atm10_smoke as s

STUB = """from pathlib import Path
import os
import sys
root=Path('atm10-ci-world')
print('::warning::THIS-PRIVATE-STRING-MUST-NOT-LEAK', flush=True)
print('Done (0.4s)! For help, type "help"', flush=True)
for cmd in sys.stdin:
    cmd=cmd.strip()
    if cmd=='scoreboard players set persist_atm10 atmcitest 87':
        (root/'data').mkdir(parents=True)
        (root/'data'/'scoreboard.dat').write_bytes(b'87')
    if cmd=='scoreboard players get persist_atm10 atmcitest':
        assert (root/'data'/'scoreboard.dat').read_bytes()==b'87'
        print('persist_atm10 has 87 [atmcitest]',flush=True)
    if cmd=='stop':
        (root/'level.dat').write_bytes(b'offline mock not a real world')
        print('ThreadedAnvilChunkStorage: All dimensions are saved',flush=True)
        break
"""

def check(official):
    for evil, code in [("../outside","UNSAFE_ZIP_PATH"),("/absolute","UNSAFE_ZIP_PATH"),
                       ("x\\y","UNSAFE_ZIP_PATH"),("n:not-file","UNSAFE_ZIP_PATH")]:
        buf=io.BytesIO()
        with ZipFile(buf,"w") as z:
            z.writestr(evil,"")
        with ZipFile(buf) as z:
            try: s.inspect_zip(z)
            except s.Blocked as exc: assert str(exc)==code
            else: assert False
    with tempfile.TemporaryDirectory() as d:
        with mock.patch.object(s,"download",side_effect=AssertionError("download should not run")), \
             mock.patch.dict(s.os.environ,{"ATM10_EULA_ACCEPTED":"false"}), redirect_stdout(io.StringIO()):
            try: s.main(False)
            except s.Blocked as exc: assert str(exc)=="EULA_CONFIRMATION_REQUIRED"
            else: assert False
        path=Path(d)
        if official:
            def offline_copy(url, dst, cap, checksum, cwd, log):
                assert dst.parent.is_dir() and cap==s.SERVER_BYTES and checksum==s.SERVER_SHA
                # Same filesystem is not needed; avoid copying another 1.2GiB.
                dst.symlink_to(Path(official).resolve())
            with mock.patch.object(s,"download",offline_copy), \
                 mock.patch.object(s.shutil,"disk_usage",return_value=mock.Mock(free=14*s.GiB)), \
                 redirect_stdout(io.StringIO()) as captured:
                s.main(True)
            assert "zip_bytes=1265038402; expanded_bytes=1456714588; mod_jars=468" in captured.getvalue()
        env=path/'server.properties'
        env.write_text("online-mode=false\nserver-ip=0.0.0.0\nenable-rcon=true\n")
        s.set_properties(path)
        cfg=env.read_text()
        assert all(M in cfg for M in ("online-mode=true","server-ip=127.0.0.1","enable-rcon=false"))
        assert all(M not in cfg for M in ("online-mode=false","server-ip=0.0.0.0","enable-rcon=true"))
        log=path/'mock.raw.log'
        with redirect_stdout(io.StringIO()) as captured:
            for n in (1,2):
                s.run_boot([sys.executable,"-c",STUB],path,log,n)
        assert "persisted" in captured.getvalue()
        assert "saved2" in captured.getvalue()
        assert "PRIVATE" not in captured.getvalue() and "PRIVATE" in log.read_text()
        with redirect_stdout(io.StringIO()):
            try: s.run_boot([sys.executable,"-c","raise SystemExit(137)"],path,log,1)
            except s.Blocked as exc: assert str(exc)=="DONE_UNSEEN_PROCESS_EXITED"
            else: assert False
    print("Offline only: unsafe ZIP paths, EULA, pinned upstream structure, forced listener/auth settings,")
    print("mocked two boots, persistence, graceful exits, failed boot, and raw log isolation passed.")

if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv)>1 else None)
