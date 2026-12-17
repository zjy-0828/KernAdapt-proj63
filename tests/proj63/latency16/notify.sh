#!/bin/bash
# Compare the same real two-edge PI chain across service notification mechanisms.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
img=$r/images
export SEPARATE_LINES=1
base=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,),48,39,45,55,40,56
case $1 in
 ipi|wake|build-ipi|build-wake)
  if [[ $1 == *ipi ]]; then
   name=peer-notify; keys="$base,59"
  else
   name=single-wait; keys="$base,60"
  fi
  if [[ $1 == build-* ]]; then
   python3 -B "$t/checked.py" "$r/raw/$name-diag" --tiers
   "$t/trials.sh" time "$name" "$keys" 3
  else
   "$t/trials.sh" diag "$name-diag" "$keys" 3 protected stress-tier
  fi
  ;;
 ordinary|poll)
  # 9,12,17,20,26,27. Controls without an active service job, both
  # readers displaced, and independently displaced reader 0 or 1.
  params='p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xc121200'
  if [[ $1 == ordinary ]]; then
   params="$params p63.short=320000 p63.long=1600000 p63.med=4000000"
  else
   params="idle=poll $params p63.short=1600000 p63.long=4800000 p63.med=12000000"
  fi
  root="$r/notify-$1"
  "$t/pilot.sh" "$root" "$params" N="$img/aligned5/N/bzImage" \
   D="$img/retire-join/C/bzImage" V="$img/peer-notify/C/bzImage" \
   W="$img/single-wait/C/bzImage" --blocks 4 --timeout 290
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs ND NV NW DV DW VW
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  python3 -B "$t/join_cost.py" "$root" "$root-stats/exit-order.csv"
  ;;
 *) exit 2 ;;
esac
