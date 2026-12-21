"""Give the locked SDK an OS parent whose only children belong to the game."""
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve()
STATUSES=("normal","adapter_failed","timed_out","interrupted","residual_after_exit","session_unverified")
EXIT_CODES=(0,10,11,12,13,14)


def run_client(kit, launcher, console, proof):
    result=subprocess.run([sys.executable,"-IB",str(HERE),str(kit),str(launcher),str(console),str(proof)],
                          stdin=subprocess.DEVNULL,check=False)
    return dict(zip(EXIT_CODES,STATUSES,strict=True)).get(result.returncode,"session_unverified")


def main(args):
    if len(args)!=4 or not all(Path(arg).is_absolute() for arg in args):
        return 14
    kit,launcher,console,proof=map(Path,args)
    sys.path.insert(0,str(kit))
    from client_session import STATUS,run
    result=run((str(launcher),),console,proof,lock_fd=None)
    return STATUS[result]


if __name__=="__main__":
    raise SystemExit(main(sys.argv[1:]))
