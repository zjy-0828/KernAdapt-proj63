#!/bin/bash
# Only follow a real boost across an empty waiter tree. Check both fixed budgets.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
img=$r/images
base=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,),58
export SEPARATE_LINES=1
case $1 in
 trace)
  "$t/trials.sh" owner-trace trace-rekey "$base,65"
  "$t/trials.sh" owner-trace trace-rekey-wide "$base,61,65"
  ;;
 events)
  exec 8>>"$r/series.lock"
  flock 8
  for name in trace-rekey trace-rekey-wide; do
   python3 -B "$t/boot.py" "$img/$name/C/bzImage" "$r/raw/$name" \
    'p63.n=512 p63.u=10000 p63.warm=128 p63.mask=0xc p63.short=32000 p63.long=1600000 p63.med=4000000' --timeout 160
  done
  python3 -B "$t/owner_trace.py" "$r/raw/trace-"{rekey,rekey-wide} >"$r/rekey-exits.csv"
  python3 -B "$t/review/rekey.py" "$r/raw/trace-"{owner,wide,rekey,rekey-wide} >"$r/rekey-switch.csv"
  ;;
 wide|normal|build-wide|build-normal)
  if [[ $1 == *wide ]];then
   name=rekey-wide; keys="$base,61,65"
  else
   name=rekey; keys="$base,65"
  fi
  if [[ $1 == build-* ]];then
   python3 -B "$t/checked.py" "$r/raw/$name-diag" --tiers
   "$t/trials.sh" time "$name" "$keys" 0
   "$t/trials.sh" aged "$name-xm" "$keys" 0 1 0
  else
   "$t/trials.sh" diag "$name-diag" "$keys" 0 protected stress-tier
  fi
  ;;
 ctrl|xm)
  if [[ $1 == ctrl ]];then
   ref=aligned5; suffix=; mask=0x1e
  else
   ref=xm5; suffix=-xm; mask=0xc
  fi
  root="$r/rekey-$1"
  params="p63.n=512 p63.u=10000 p63.warm=128 p63.mask=$mask p63.short=32000 p63.long=1600000 p63.med=4000000"
  "$t/pilot.sh" "$root" "$params" N="$img/$ref/N/bzImage" C="$img/late-owner$suffix/C/bzImage" \
    U="$img/rekey$suffix/C/bzImage" R="$img/rekey-wide$suffix/C/bzImage" --blocks 4 --timeout 160
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs NC NU NR CU CR UR
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  ;;
 *) exit 2 ;;
esac
