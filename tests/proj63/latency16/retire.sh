#!/bin/bash
# Compare the same real two-edge PI chain across retirement policies.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
img=$r/images
export SEPARATE_LINES=1
base=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,),48,39,45,55,40
case $1 in
 probe)
  "$t/trials.sh" join-probe probe-join "$base"
  "$t/trials.sh" join-probe probe-retire "$base,56"
  ;;
 events)
  exec 8>>"$r/series.lock"
  flock 8
  for name in probe-join probe-retire; do
   python3 -B "$t/boot.py" "$img/$name/C/bzImage" "$r/raw/$name" \
    'p63.n=512 p63.u=10000 p63.warm=128 p63.mask=0x101000 p63.short=320000 p63.long=1600000 p63.med=4000000' --timeout 165
  done
  python3 -B "$t/join_probe.py" "$r/raw/probe-"{join,retire} >"$r/join-exits.csv"
  ;;
 check|check-window|build|build-window)
  name=retire-join
  keys="$base,56"
  if [[ $1 == *-window ]]; then
   name=retire-window
   keys="$keys,57"
  fi
  if [[ $1 == check* ]]; then
   "$t/trials.sh" diag "$name-diag" "$keys" 3 protected stress-tier
  else
   python3 -B "$t/checked.py" "$r/raw/$name-diag" --tiers
   "$t/trials.sh" time "$name" "$keys" 3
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
  root="$r/retire-$1"
  "$t/pilot.sh" "$root" "$params" N="$img/aligned5/N/bzImage" \
   J="$img/select-join/C/bzImage" D="$img/retire-join/C/bzImage" \
   W="$img/retire-window/C/bzImage" --blocks 4 --timeout 290
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs NJ ND NW JD JW DW
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  python3 -B "$t/join_cost.py" "$root" "$root-stats/exit-order.csv"
  ;;
 *) exit 2 ;;
esac
