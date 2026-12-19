#!/bin/bash
set -euo pipefail
cd ~/ka-stage3-1220/repo
export S=$HOME/ka-stage3-1220 L=$HOME/ka-stage3-1220/lab/linux T=$PWD/tests/proj63/stage3 A=$HOME/ka-coop-1218/deployment-1/build KA_LAB=$HOME/ka-stage3-1220/lab PYTHONDONTWRITEBYTECODE=1
exec >>"$S/logs/udfbuild01.log" 2>&1
trap 'echo $? >"$S/logs/udfbuild01.rc"' EXIT
date -Is; cat /proc/sys/kernel/random/boot_id
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -w 1200 9 || exit 75
if ps -eo comm=,args= | grep -E '^(qemu-system|cc1 |make |ninja |python[^ ]* .*(resume_control|[k]a-coop-1218|[p]roj63/))' | cut -c1-180 | grep .; then exit 75; fi
if lslocks -n -o PATH | grep -E 'guest\.lock|/ka-coop-1218/'; then exit 75; fi
echo 'Acquired host-heavy.lock'
echo "$(date -Is) start udfbuild01 $(git rev-parse HEAD)" >> "$S/queue.tsv"
export KA_LAB=$S/candidate
test "$(cat ../logs/freeze03.rc)" = 0
for a in reader:11111 spin:11100 native:11111 writer:11110; do
  arm=${a%:*}; b=${a#*:}
  echo "UDF $arm $b"
  KA_RUN=$S/u01-$arm KA_UDF=$arm KA_UDF_DIAG=1 bash "$T/stage.sh" "$b" 11
done
date -Is
