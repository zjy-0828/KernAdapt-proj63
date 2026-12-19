#!/bin/bash
set -euo pipefail
cd ~/ka-stage3-1220/repo
export S=$HOME/ka-stage3-1220 L=$HOME/ka-stage3-1220/lab/linux T=$PWD/tests/proj63/stage3 A=$HOME/ka-coop-1218/deployment-1/build KA_LAB=$HOME/ka-stage3-1220/lab PYTHONDONTWRITEBYTECODE=1
exec >>"$S/logs/batch03.log" 2>&1
trap 'echo $? >"$S/logs/batch03.rc"' EXIT
date -Is; cat /proc/sys/kernel/random/boot_id
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -w 1200 9 || exit 75
if ps -eo comm=,args= | grep -E '^(qemu-system|cc1 |make |ninja |python[^ ]* .*(resume_control|[k]a-coop-1218|[p]roj63/))' | cut -c1-180 | grep .; then exit 75; fi
if lslocks -n -o PATH | grep -E 'guest\.lock|/ka-coop-1218/'; then exit 75; fi
echo 'Acquired host-heavy.lock'
echo "$(date -Is) start batch03 $(git rev-parse HEAD)" >> "$S/queue.tsv"
export KA_LAB=$S/candidate
python3 "$T/guest.py" "$S/cancel02/bzImage" "$S/busy.cpio" "$S/cancel02/progress-4-21" 4 ka_cancel=progress 'KA_CANCEL END mode=progress'
python3 -IB "$S/team3/cancel_check.py" "$S" --progress > "$S/results/progress-audit.json"
( set -e
 python3 -B "$S/team1/run.py" smoke03 --boots 1
 python3 -B "$S/team1/run.py" paired03 --boots 19 --arms reader spin
) > "$S/logs/udf03.log" 2>&1 & u=$!
wait "$u" && echo 0 > "$S/logs/udf03.rc" || echo $? > "$S/logs/udf03.rc"
for pair in N:00000 W:01000 R:01100; do
 echo "arm $pair"
 KA_RUN="$S/press02-${pair%:*}" bash "$T/stage.sh" "${pair#*:}" 00 pressure
done
date -Is
