#!/bin/bash
set -euo pipefail
r=results/dec16
t=tests/proj63/latency16
for name in "$@";do
 for action in check run;do
  test ! -e "$r/$name-$action.record"
  taskset -c 28,30 python3 -B "$t/study.py" "$name" "$action" 2>&1| tee "$r/$name-$action.record"
 done
 taskset -c 28,30 python3 -B "$t/independent.py" "$r/$name-check" "$r/${name}12" "$r/independent-$name" --stats "$r/${name}12-stats"
 taskset -c 28,30 python3 -B "$t/export_study.py" "$name"
 taskset -c 28,30 python3 -B "$t/phases.py" "$r/${name}12" "$r/${name}12-phases"
 "$t/role_cost.sh" "$name"
done
