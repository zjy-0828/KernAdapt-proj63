#!/bin/bash
set -euo pipefail
cd ~/ka-stage3-1220/repo
export S=$HOME/ka-stage3-1220 L=$HOME/ka-stage3-1220/lab/linux T=$PWD/tests/proj63/stage3 A=$HOME/ka-coop-1218/deployment-1/build KA_LAB=$HOME/ka-stage3-1220/lab PYTHONDONTWRITEBYTECODE=1
exec >>"$S/logs/freeze03.log" 2>&1
trap 'echo $? >"$S/logs/freeze03.rc"' EXIT
date -Is; cat /proc/sys/kernel/random/boot_id
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -w 1200 9 || exit 75
if ps -eo comm=,args= | grep -E '^(qemu-system|cc1 |make |ninja |python[^ ]* .*(resume_control|[k]a-coop-1218|[p]roj63/))' | cut -c1-180 | grep .; then exit 75; fi
if lslocks -n -o PATH | grep -E 'guest\.lock|/ka-coop-1218/'; then exit 75; fi
echo 'Acquired host-heavy.lock'
echo "$(date -Is) start freeze03 $(git rev-parse HEAD)" >> "$S/queue.tsv"
export KA_LAB=$S/candidate
KA_RUN="$S/prepare03" bash "$T/stage.sh" prepare
KA_RUN="$S/joint03" bash "$T/stage.sh" 11111 11 guard chain_check regress joint
python3 "$T/guest.py" "$S/joint03/bzImage" "$S/busy.cpio" "$S/joint03/joint" 6 'p63.guard=1 p63.chaincheck=1 p63.check=1 ka_joint=0' 'P63GUARD PASS' 'P63CHAIN PASS' 'P63CHECK PASS' 'KA_JOINT END'
date -Is
