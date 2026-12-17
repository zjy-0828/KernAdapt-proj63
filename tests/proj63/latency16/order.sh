#!/bin/bash
# Unassisted symmetric workload trial. These results are separate from all
# jobs using an extra service task. Include the two-reader cases without M.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
img=$r/images
core=$(cut -c1-2 kernel/patches/latency16/series|paste -sd,)
export SEPARATE_LINES=1

pilot() {
 local root=$r/$1
 "$t/pilot.sh" "$root" "$2" N="$img/aligned5/N/bzImage" \
  F="$img/aligned5/C/bzImage" G="$img/order-curr/C/bzImage" H="$img/order-watch/C/bzImage" \
  --blocks 4 --timeout 220
 python3 -B "$t/stats.py" "$root" "$root-stats" --pairs NF NG NH FG FH GH
 python3 -B "$t/replay.py" "$root" "$root-stats"
 python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
 python3 -B "$t/phases.py" "$root" "$root-phases"
 python3 -B "$t/ledger.py" "$root" "$root-stats"
 python3 -B "$t/join_cost.py" "$root" "$root-stats/exit-order.csv"
}

case $1 in
 check) "$t/trials.sh" diag order-curr-diag "$core,48" 0 protected stress-tier ;;
 check-watch) "$t/trials.sh" diag order-watch-diag "$core,48,49" 0 protected stress-tier ;;
 build)
  for label in curr watch; do
   python3 -B "$t/checked.py" "$r/raw/order-$label-diag" --tiers
   grep -q 'P63ORDER PASS' "$r/raw/order-$label-diag/serial.log"
   suffix=48
   if [[ $label == watch ]]; then suffix=48,49;fi
   "$t/trials.sh" time "order-$label" "$core,$suffix" 0
  done
  ;;
 default)
  pilot ordinary-order5 'p63.n=512 p63.u=10000 p63.warm=128 p63.mask=0xc120000 p63.short=32000 p63.long=1600000 p63.med=4000000'
  ;;
 idle-only)
  pilot only-idle-order5 'idle=poll p63.n=512 p63.u=10000 p63.warm=128 p63.mask=0xc120000 p63.short=32000 p63.long=1600000 p63.med=4000000'
  ;;
 poll)
  pilot polling-order5 'idle=poll p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xf121200 p63.short=320000 p63.long=4800000 p63.med=12000000'
  ;;
 *) exit 2 ;;
esac
