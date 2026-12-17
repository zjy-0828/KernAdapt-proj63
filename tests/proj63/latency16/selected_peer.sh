#!/bin/bash
# Reuse the original controls for the local-service policy follow-up.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
img=$r/images
core=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,)
suffix=48,39,45,55
export SEPARATE_LINES=1
case $1 in
 check) "$t/trials.sh" diag select-peer-diag "$core,$suffix" 3 protected stress-tier ;;
 build)
  python3 -B "$t/checked.py" "$r/raw/select-peer-diag" --tiers
  "$t/trials.sh" time select-peer "$core,$suffix" 3
  ;;
 compare|ordinary)
  root="$r/select-window"
  params='idle=poll p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xf121200 p63.short=1600000 p63.long=4800000 p63.med=12000000'
  if [[ $1 == ordinary ]]; then
   root="$r/select-default"
   params='p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xf121200 p63.short=320000 p63.long=1600000 p63.med=4000000'
  fi
  "$t/pilot.sh" "$root" "$params" N="$img/aligned5/N/bzImage" \
   V="$img/current-assist/C/bzImage" C="$img/select-peer/C/bzImage" \
   Z="$img/eager-peer/C/bzImage" --blocks 4 --timeout 290
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs NV NC NZ VC VZ CZ
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  python3 -B "$t/join_cost.py" "$root" "$root-stats/exit-order.csv"
  ;;
 *) exit 2 ;;
esac
