#!/bin/bash
# SPDX-License-Identifier: MIT
# AI-assisted stage-three queue. Every phase has a unique output and receipt.
set -euo pipefail
export S=$HOME/ka-stage3-1220
cd "$S/repo"
export KA_LAB=$S/candidate T=$PWD/tests/proj63/stage3 PYTHONDONTWRITEBYTECODE=1
export KA_PRESS_PREFIX=press03
export LC_ALL=C
out=$S/logs/$1
mkdir "$out"
exec >>"$out/status" 2>&1
trap 'echo $? > "$out/rc"' EXIT
trap 'exit 143' TERM HUP INT
mark() { echo "$(date -Is) $*" | tee -a "$S/queue.tsv"; }
head=$(git rev-parse HEAD)
mark "waiting $1 $head"
while ! test -e "$S/logs/finish02/rc"; do sleep 15; done
grep -q 'end finish02 failures=' "$S/logs/finish02/status" || exit 75
exec 8>>"$S/local-queue.lock"
flock -w 300 8 || exit 73
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
# Never compete with another session even if it does not honor the same lock.
while true; do
  flock -w 18000 9 || exit 75
  if ! ps -eo comm=,args= | grep -E '^(qemu-system|cc1 |make |ninja |python[^ ]* .*(resume_control|[k]a-coop-1218|[p]roj63/))' | cut -c1-180 | grep . &&
     ! lslocks -n -o PATH | grep -E 'guest\.lock|/ka-coop-1218/'; then break; fi
  flock -u 9
  sleep 30
done
mark "lease acquired $1"
test "$(git rev-parse --abbrev-ref HEAD)" = research/ka-stage3-1220
git diff --exit-code "$head" -- tests/proj63/stage3/{stage.sh,guest.py,pressure.c,pressure_check.py} kernel/patches patches/proj63
(cd "$KA_LAB/linux"; sha256sum -c "$KA_LAB/functional.sha256")
git rev-parse HEAD > "$out/revision"
failed=0
phase() {
  local n=$1 rc
  shift
  mark "begin $n"
  set +e
  ( set -e; "$@" ) > "$out/$n.log" 2>&1
  rc=$?
  set -e
  echo "$rc" >"$out/$n.rc"
  mark "end $n rc=$rc"
  if (( rc )); then failed=1; fi
}
complete() {
  local group=$1 pilot=$2
  local driver=$T/../stage3-lab/recover/replay.py
  python3 -IB "$driver" "$S" --group "$group" --run --through "$pilot" > "$out/$group-pilot.json"
  python3 -IB "$driver" "$S" --group "$group" --run > "$out/$group.json"
  python3 -IB "$driver" "$S" --group "$group" | cmp - "$out/$group.json"
}
more_configs() {
  local pi dh arm failure=0
  export KA_OBJ=$S/team4/extra02/obj
  mkdir "$S/team4/extra02"
  for dh in 00 01 10; do
    for pi in 01000 01010 01100 01110 11000; do
      arm=$pi-$dh
      if [[ -f $S/team4/extra01/$arm/passed ]]; then continue; fi
      bash "$S/team4/matrix.sh" "follow02-$arm" "$arm" || failure=1
    done
  done
  python3 -IB "$S/team4/audit48.py" "$S" --complete > "$out/matrix.json"
  return "$failure"
}
phase combined complete combined 7
phase backend complete backend 1
phase matrix more_configs
mark "end $1 failures=$failed"
exit "$failed"
