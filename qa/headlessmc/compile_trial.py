"""Compile only the test adapter and the selected product's actual companion setup."""
import os
from pathlib import Path
import subprocess
import sys
import zipfile

product, sdk, out = map(Path, sys.argv[1:])
libs = [sdk / line.split()[1] for line in (product / "dependencies.sha256").read_text().splitlines() if line]
api = out.parent / "numen_api.jar"
with zipfile.ZipFile(libs[0]) as mineai:
    api.write_bytes(mineai.read("META-INF/jarjar/com.dwinovo.numen.api.numen_api-neoforge-1.21.1-0.1.4.jar"))
subprocess.run(["javac", "--release", "21", "-proc:none", "-encoding", "UTF-8",
                "-cp", os.pathsep.join(map(str, [api, *libs])), "-d", out,
                product / "qa/stall/CompanionSetup.java", Path(__file__).with_name("Trial.java")], check=True)
