#!/bin/bash
# SPDX-License-Identifier: MIT
# Codex-assisted stand-alone local KVM entry point. Never install or boot on the host.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
repo=$(realpath "$t/../../..")
op=${1:-help}
case "$op" in
  check|build|smoke|qualify|study|full) ;;
  offline) exec bash "$t/offline.sh" "${2:-all}" ;;
  *)
    echo 'Usage: bash run.sh {check|build|smoke|qualify|study|full} [NEW_OUTPUT_DIRECTORY]'
    echo '       bash run.sh offline [all|quick|data]'
    echo 'check is read-only; smoke through full build into a new tree by default.'
    echo 'To reuse an existing completed private build set KA_REUSE=/absolute/build.'
    [[ $op = help ]] && exit 0 || exit 2 ;;
esac
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8
if [[ $op == check ]]; then
  exec python3 -B "$t/preflight.py"
fi
out=$(realpath -m "${2:-$repo/results/coop-runs/$(date -u +%Y%m%dT%H%M%SZ)-$op}")
[[ ! -e "$out" && ! -L "$out" ]] || { echo "Choose an unused output directory: $out" >&2; exit 1; }
mkdir -p "$(dirname "$out")"
mkdir "$out"
cd "$repo"
exec 8>>"$(git rev-parse --git-path ka-cooperation.lock)"
flock -n 8 || { echo 'Another cooperation driver is active' >&2; exit 1; }
trap 'echo "Stopped at line $LINENO. Preserve $out for diagnosis." >&2' ERR
echo "Writing $out"
export KA_LAB="$out/build"
if [[ -n ${KA_REUSE:-} ]]; then
  [[ "$op" != build ]]
  KA_LAB=$(realpath "$KA_REUSE")
fi
export JOBS=${JOBS:-12}
unset KA_PLAIN
read -r KA_MAIN_CPU KA_CPUS < <(python3 -B "$t/preflight.py" --out "$out/host.json" --pins)
export KA_MAIN_CPU KA_CPUS
git rev-parse HEAD > "$out/source.txt"
git status --porcelain=v1 -uno >> "$out/source.txt"
timed_log() {
  local base=$1 start
  shift
  start=$SECONDS
  echo "[$(date -u +%T)] $base"
  "$@" >"$out/$base.log" 2>&1 || { tail -35 "$out/$base.log" >&2; return 1; }
  printf '%s\t%d\n' "$base" "$((SECONDS-start))" >>"$out/seconds.tsv"
  tail -1 "$out/$base.log"
}
if [[ -z ${KA_REUSE:-} ]]; then
  for flavor in diag off measure; do
    timed_log "kernel-$flavor" bash "$t/kernel.sh" "$flavor"
  done
  # The legacy-only build is kept separate; never overwrite the experimental ELF.
  plain="$out/plain"
  mkdir "$plain"
  for link in linux diag; do ln -s "$KA_LAB/$link" "$plain/$link"; done
  timed_log plain-loader env KA_LAB="$plain" KA_PLAIN=1 bash "$t/loader.sh" diag
  timed_log plain-pack env KA_LAB="$plain" bash "$t/pack.sh"
  timed_log plain-guest env KA_LAB="$plain" python3 -B "$t/guest.py" "$out/plain-guest" diag base regress
  python3 -B "$t/receipt.py" "$out/plain-guest" > "$out/plain-receipt.txt"
  timed_log loader bash "$t/loader.sh" diag
  timed_log pack bash "$t/pack.sh"
  (cd "$KA_LAB"; sha256sum */arch/x86/boot/bzImage */.config guest.cpio bpf/scx_lockcoop{,.bpf.o} > ready.sha256)
  python3 -B - "$KA_LAB" "$t" <<'PY'
from pathlib import Path
from hashlib import sha256
import json,sys
lab,t=map(Path,sys.argv[1:])
repo=t.parents[2]
sc=repo/'src/lockcoop/src/sched_ext'
files=[*t.glob("*.c"),*t.glob("*.h"),t/'Kbuild',t/'init',t/'scx.config',sc/'scx_lockcoop.c',
       sc/'scx_lockcoop.bpf.c',*sc.glob('include/scx/*.h'),
       *(t.parent/'latency16'/name for name in
         ['bench.c','regress.c','guard.c','chain_check.c','assist_check.c','config'])]
(lab/'sources.json').write_text(json.dumps({str(p.relative_to(repo)):sha256(p.read_bytes()).hexdigest()
        for p in sorted(files)},indent=2)+'\n')
PY
else
  python3 -B - "$KA_LAB" "$repo" <<'PY'
import hashlib,json,sys
from pathlib import Path
lab,repo=map(Path,sys.argv[1:])
for f,h in json.loads((lab/'sources.json').read_text()).items():
    if hashlib.sha256((repo/f).read_bytes()).hexdigest()!=h:
        raise SystemExit('build input changed: '+f)
PY
fi
(cd "$KA_LAB"; sha256sum --strict -c ready.sha256) > "$out/verified-build.txt"
if [[ $op == build ]]; then exit 0; fi
if [[ $op == smoke ]]; then
  timed_log smoke python3 -B "$t/smoke.py" "$out/smoke"
  python3 -B "$t/smoke.py" "$out/smoke" --replay
  exit 0
fi
timed_log qa3 python3 -B "$t/suite.py" "$out/qa3"
timed_log pilotB python3 -B "$t/pilot.py" "$out/pilotB"
timed_log witnesses python3 -B "$t/witnesses.py" "$out/qa3" "$out/witness"
timed_log pilot-replay python3 -B "$t/pilot.py" "$out/pilotB" --replay
timed_log pilot-recount python3 -B "$t/recount.py" --pilot "$out/pilotB"
timed_log control-test python3 -B "$t/test_control.py" "$out/pilotB" "$out/qa3"
if [[ $op == qualify ]]; then exit 0; fi
scenes=(chain quiet periodic hot r8-ext r9-ext r8-fifo r9-fifo)
dirs=()
for n in "${scenes[@]}"; do
  dirs+=("$out/formal-$n")
  python3 -B "$t/formal.py" prepare "$out/formal-$n" --names "$n" --qa "$out/qa3" --pilot "$out/pilotB"
done
for d in "${dirs[@]}"; do
  timed_log "$(basename "$d")" python3 -B "$t/formal.py" run "$d"
done
timed_log formal-replay python3 -B "$t/stats.py" "$out/report" --all "${dirs[@]}"
timed_log formal-recount python3 -B "$t/recount.py" --report "$out/report" "${dirs[@]}"
timed_log chain-order python3 -B "$t/order_check.py" "$out/formal-chain" "$out/chain-order.csv"
timed_log quiet-order python3 -B "$t/order_check.py" "$out/formal-quiet" "$out/quiet-order.csv"
timed_log reader-order python3 -B "$t/reader_order.py" "$out/reader-order.csv" "${dirs[@]:4}"
timed_log stream-order python3 -B "$t/stream_order.py" "$out/stream-order" "$out/formal-periodic" "$out/formal-hot"
if [[ $op == study ]]; then exit 0; fi
timed_log register-control python3 -B "$t/control.py" prepare "$out/control" --qa "$out/qa3" --pilot "$out/pilotB"
timed_log control python3 -B "$t/control.py" run "$out/control"
timed_log control-replay python3 -B "$t/control_stats.py" "$out/control" "$out/control-report"
timed_log control-check python3 -B "$t/verify_decisions.py" "$out/control" "$out/pilotB" "$out/control-check.csv"
timed_log recovery python3 -B "$t/recovery.py" "$out/control" "$out/control-recovery.json"
timed_log clocks python3 -B "$t/clock_domains.py" "$out/domains" "${dirs[@]}" --control "$out/control"
echo "All live batches verified. Separate estimates in $out/report and $out/control-report."
