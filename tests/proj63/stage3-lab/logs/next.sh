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
exec 8>>"$S/local-queue.lock"
flock -n 8 || exit 73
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
git diff --exit-code "$head" -- tests/proj63/stage3 kernel/patches patches/proj63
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
legacy() {
  if [[ -e $S/legacy01 || $(cat "$S/logs/legacy01.rc" 2>/dev/null) == 0 ]]; then
    test -e "$S/legacy01/B/built"
  else
    bash "$T/legacy-build.sh" legacy01
  fi
  python3 "$T/legacy.py" "$S/legacy01" --run > "$out/legacy.json"
  python3 "$T/legacy.py" "$S/legacy01" | cmp - "$out/legacy.json"
}
pressure() {
  python3 "$S/team5/host.py" > "$out/pressure-before.json"
  bash "$S/team5/pressure.sh" run --through 1
  bash "$S/team5/pressure.sh" run
  python3 "$S/team5/host.py" > "$out/pressure-after.json"
  bash "$S/team5/pressure.sh" replay
  python3 "$S/team5/report.py" "$S/team5/press03/matrix.json" > "$out/pressure.md"
}
more() {
  bash "$T/ops-build.sh" ops01
  python3 "$T/ops.py" "$S/ops01" --run > "$out/ops.json"
  python3 "$T/ops.py" "$S/ops01" | cmp - "$out/ops.json"
}
soak() {
  local j=$S/joint03/soak01 pid
  test ! -e "$j"
  (cd "$S/joint03"; sha256sum -c files.sha256)
  python3 "$S/team5/host.py" > "$out/soak-before.json"
  (sleep 15; python3 "$S/team5/host.py" "$j" > "$out/soak-live.json") &
  pid=$!
  python3 "$T/guest.py" "$S/joint03/bzImage" "$S/busy.cpio" "$j" 6 'p63.guard=1 p63.chaincheck=1 p63.check=1 ka_joint=1801' 'P63GUARD PASS' 'P63CHAIN PASS' 'P63CHECK PASS' 'KA_JOINT END' --timeout 2350
  python3 "$S/team5/host.py" > "$out/soak-after.json"
  wait "$pid"
  python3 -IB "$S/team6/review_joint.py" "$S" --soak > "$out/soak-review.json"
  python3 -IB "$S/team5/intervals.py" "$j" --live "$out/soak-live.json" > "$out/soak-intervals.json"
}
test ! -e "$S/team4/smoke02"
phase config env KA_OBJ="$S/cfg01-11111-11/obj" bash "$S/team4/matrix.sh" smoke02 11111-11
phase regression legacy
phase performance pressure
if [[ $(cat "$out/config.rc") == 0 ]]; then
  phase matrix bash "$S/team4/matrix.sh" batch01 rest
  phase configs python3 -IB "$S/team4/audit.py" "$S" --complete
fi
phase extra more
phase stability soak
mark "end $1 failures=$failed"
exit "$failed"

