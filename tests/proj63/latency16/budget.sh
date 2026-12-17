#!/bin/bash
# Compare the same real two-edge PI chain across bounds on post-donation observation.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
img=$r/images
export SEPARATE_LINES=1
base=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,),48,39,45,55,40,56
case $1 in
 trace)
  "$t/trials.sh" join-probe probe-iterations "$base,63"
  "$t/trials.sh" join-probe probe-budget "$base,63,64"
  ;;
 events)
  exec 8>>"$r/series.lock"
  flock 8
  for name in probe-iterations probe-budget; do
   python3 -B "$t/boot.py" "$img/$name/C/bzImage" "$r/raw/$name" \
    'p63.n=512 p63.u=10000 p63.warm=128 p63.mask=0x101000 p63.short=320000 p63.long=1600000 p63.med=4000000' --timeout 165
  done
  python3 -B "$t/join_probe.py" "$r/raw/probe-"{iterations,budget} >"$r/budget-exits.csv"
  ;;
 iterations|time|build-iterations|build-time)
  if [[ $1 == *iterations ]]; then
   name=join-iterations; keys="$base,63"
  else
   name=join-budget; keys="$base,63,64"
  fi
  if [[ $1 == build-* ]]; then
   python3 -B "$t/checked.py" "$r/raw/$name-diag" --tiers
   "$t/trials.sh" time "$name" "$keys" 3
  else
   "$t/trials.sh" diag "$name-diag" "$keys" 3 protected stress-tier
  fi
  ;;
 ordinary|poll)
  # Restrict the experiment to the two-reader cases with M0 and M1.
  params='p63.n=512 p63.u=10000 p63.warm=128 p63.mask=0x101000'
  if [[ $1 == ordinary ]]; then
   params="$params p63.short=320000 p63.long=1600000 p63.med=4000000"
  else
   params="idle=poll $params p63.short=1600000 p63.long=4800000 p63.med=12000000"
  fi
  root="$r/budget-$1"
  "$t/pilot.sh" "$root" "$params" N="$img/aligned5/N/bzImage" \
   D="$img/retire-join/C/bzImage" Q="$img/join-iterations/C/bzImage" \
   Y="$img/join-budget/C/bzImage" --blocks 4 --timeout 290
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs ND NQ NY DQ DY QY
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  python3 -B "$t/join_cost.py" "$root" "$root-stats/exit-order.csv"
  ;;
 *) exit 2 ;;
esac
