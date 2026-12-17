#!/bin/bash
# Four independent rotations of the same pressure fixture on the native, integrated, F and V2 lock paths.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
p=kernel/patches/latency16
e=evidence/proj63/2026-12-16-latency/pressure/tiers5
s=tiers5
diag=$(PYTHONPATH=$t python3 -B -c 'from study import v2; print(v2()["diagnostic"])')
mapfile -t added < <(tail -n "+$(($(wc -l <"$p/series")+1))" "$p/series-v2" |cut -c1-2)
case $1 in
 controls)
  if [[ ! -d $r/images/tier5 ]];then
   SEPARATE_LINES=1 "$t/trials.sh" controls tier5
  fi
  for f in tier5/N tier5/P notify-cancel/C "$diag/C"; do
   (cd "$r/images/$f" && sha256sum --quiet -c SHA256SUMS && grep -q '~22.04.5)' compile.h)
   cmp "$t/fair.c" "$r/images/$f/fair.c"
   cmp "$r/images/tier5/N/compile.h" "$r/images/$f/compile.h"
  done
  ;;
 run)
  "$t/pressure_v2.sh" controls
  "$t/pressure.sh" "$s" tier5 tier5 notify-cancel "$diag"
  ;;
 audit)
  mkdir -p "$e"
  python3 -B "$t/audit_pressure.py" "$r/$s" "$e" "${added[@]}" |tee "$e/review.txt"
  cp "$r/$s"/{tiers-cases.csv,tiers-rows.csv,plan.json,outcomes.jsonl} "$e/"
  (cd "$r" && sha256sum "$s"/??-?/{identity.json,qmp.jsonl,result.json,rows.bin,serial.log,stderr.log,schedstat.*.json} "$s"/{outcomes.jsonl,plan.json}) >"$e/raw.sha256"
  ;;
 *) exit 2 ;;
esac
