#!/bin/bash
# SPDX-License-Identifier: MIT
# Extra historical controls, distinct from the third-stage deliverable.
set -euo pipefail
export S=$HOME/ka-stage3-1220 PYTHONDONTWRITEBYTECODE=1 LC_ALL=C
cd "$S/repo"
base=$S/team3/backend
lab=$base/b01
out=$S/logs/back01
mkdir "$out"
exec >>"$out/status" 2>&1
trap 'echo $? > "$out/rc"' EXIT
trap 'exit 143' TERM HUP INT
echo "$(date -Is) wait for r02"
while ! test -e "$S/logs/r02/rc"; do sleep 30; done
grep -q 'end r02 failures=' "$S/logs/r02/status" || exit 75
exec 8>>"$S/local-queue.lock"
flock -w 300 8 || exit 75
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -w 3600 9 || exit 75
if ps -eo comm=,args= | grep -E '^(qemu-system|cc1 |make |ninja |python[^ ]* .*(resume_control|[k]a-coop-1218|[p]roj63/))' | cut -c1-180 | grep .; then exit 75; fi
if lslocks -n -o PATH | grep -E 'guest\.lock|/ka-coop-1218/'; then exit 75; fi
echo "$(date -Is) begin back01" >> "$S/queue.tsv"
git rev-parse HEAD > "$out/revision"
sha256sum "$base"/{ka15.c,backend.py,overlay.py} > "$out/inputs.sha256"
for limit in 1 20; do
  for arm in gate progress observe base rt; do
    if [[ $limit == 20 && $(cat "$out/$arm-1.rc") != 0 ]]; then continue; fi
    sha256sum --quiet -c "$out/inputs.sha256"
    echo "$(date -Is) start $arm $limit"
    rc=0
    python3 -IB "$base/backend.py" "$lab" --run --through "$limit" --arm "$arm" > "$out/$arm-$limit.json" 2> "$out/$arm-$limit.log" || rc=$?
    echo "$rc" > "$out/$arm-$limit.rc"
    echo "$(date -Is) end $arm $limit rc=$rc"
  done
done
python3 -IB "$base/backend.py" "$lab" > "$out/full.json"
echo "$(date -Is) checked back01" >> "$S/queue.tsv"

