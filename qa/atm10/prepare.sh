#!/usr/bin/env bash
set -euo pipefail
umask 077
script="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
qa="${ATM_QA_DIR:?set ATM_QA_DIR to a fresh private directory}"
[[ -d "$qa" && ! -L "$qa" && "$qa" == /* ]]
cd -- "$qa"
mkdir -p evidence
trap 'printf "ATM10 gate %s failed at shell line %s; no game was run.\n" "$1" "$LINENO" >&2' ERR
run_private() {
  local label="$1"
  shift
  "$@" > "evidence/$label.log" 2>&1 &
  local child="$!" start now
  start="$(date +%s)"
  while kill -0 "$child" 2>/dev/null; do
    sleep 10
    now="$(date +%s)"
    if (( (now-start) >= 300 )); then
      printf '%s — %s still progressing or waiting for input from official downloads.\n' "$(date -u +'%FT%TZ')" "$label"
      start="$now"
    fi
  done
  if ! wait "$child"; then
    # Do not emit processor args, complete filenames, external HTTP bodies, or full logs.
    printf 'Failed substep: %s\n' "$label" >&2
    case "$label" in
      download-pack) printf 'Pack failure lines: '; grep -Ec '"result": "FAIL' evidence/mod-stage.jsonl 2>/dev/null || true ;;
      download-runtime) printf 'Runtime receipts present: '; ls evidence/{assets,libraries-and-client}.jsonl 2>/dev/null | wc -l || true ;;
    esac
    return 1
  fi
}
case "${1:-}" in
preflight)
  command -v java python3 curl xvfb-run glxinfo >/dev/null
  java -version 2>&1 | grep -E '^(openjdk|java) version "21([."]|-)'
  python3 - <<'PY'
import os, pathlib,shutil
mem={l.split()[0].rstrip(':'):int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines()}
assert os.cpu_count()>=4,'Expected a 4-vCPU or larger runner'
assert mem['MemTotal']>=14*1024*1024,'Expected the 16 GB public standard runner, not 7 GB private runner'
assert shutil.disk_usage('.').free>=6*1024**3,'Need 6 GiB scratch space'
PY
  LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a -s '-screen 0 960x600x24 -nolisten tcp +extension GLX' glxinfo -B > evidence/glxinfo.txt
  ;;
pack)
  run_private pinned-inputs python3 -B "$script/bootstrap.py"
  run_private download-pack python3 -B "$script/stage_pack.py"
  ;;
runtime)
  run_private download-runtime python3 -B "$script/stage_runtime.py"
  ;;
prepared)
  (cd runtime; java -version >/dev/null 2>&1; exec python3 -B run_locked_processors.py) > evidence/processors.log 2>&1
  cp -- runtime/versions/1.21.1/1.21.1.jar runtime/versions/neoforge-21.1.268/neoforge-21.1.268.jar
  (cd runtime; exec python3 -B make_launch_plan.py --require-local) > evidence/classpath.log 2>&1
  ;;
*) printf 'Usage: prepare.sh {preflight|pack|runtime|prepared}\n' >&2; exit 2 ;;
esac
python3 -B "$script/report.py" "$1"
