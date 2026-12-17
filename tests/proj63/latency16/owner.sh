#!/bin/bash
# F plus a single off-CPU observation after the original mutex spin.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
img=$r/images
keys=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,),58
export SEPARATE_LINES=1
case $1 in
 check) "$t/trials.sh" diag late-owner-diag "$keys" 0 protected stress-tier ;;
 build)
  python3 -B "$t/checked.py" "$r/raw/late-owner-diag" --tiers
  "$t/trials.sh" time late-owner "$keys" 0
  "$t/trials.sh" aged late-owner-xm "$keys" 0 1 0
  ;;
 ordinary|xm)
  if [[ $1 == ordinary ]];then
   ref=aligned5; name=late-owner; mask=0x1f
  else
   ref=xm5; name=late-owner-xm; mask=0xc
  fi
  root="$r/owner-$1"
  params="p63.n=512 p63.u=10000 p63.warm=128 p63.mask=$mask p63.short=32000 p63.long=1600000 p63.med=4000000"
  "$t/pilot.sh" "$root" "$params" N="$img/$ref/N/bzImage" P="$img/$ref/P/bzImage" \
    F="$img/$ref/C/bzImage" C="$img/$name/C/bzImage" --blocks 4 --timeout 160
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs NP NF NC PF PC FC
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  ;;
 *) exit 2 ;;
esac
