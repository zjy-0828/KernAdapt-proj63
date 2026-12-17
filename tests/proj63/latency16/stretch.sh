#!/bin/bash
# Isolate X's post-spin budget and remote sampling independently.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
img=$r/images
base=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,),58
export SEPARATE_LINES=1
case $1 in
 trace)
  "$t/trials.sh" owner-trace trace-owner "$base"
  "$t/trials.sh" owner-trace trace-wide "$base,61"
  "$t/trials.sh" owner-trace trace-sparse "$base,62"
  ;;
 events)
  exec 8>>"$r/series.lock"
  flock 8
  for name in trace-owner trace-wide trace-sparse; do
   python3 -B "$t/boot.py" "$img/$name/C/bzImage" "$r/raw/$name" \
    'p63.n=512 p63.u=10000 p63.warm=128 p63.mask=0xc p63.short=32000 p63.long=1600000 p63.med=4000000' --timeout 160
  done
  python3 -B "$t/owner_trace.py" "$r/raw/trace-"{owner,wide,sparse} >"$r/owner-exits.csv"
  ;;
 wide|sparse|build-wide|build-sparse)
  if [[ $1 == *wide ]];then
   name=wide-owner; keys="$base,61"
  else
   name=sparse-owner; keys="$base,62"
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
  root="$r/stretch-$1"
  params="p63.n=512 p63.u=10000 p63.warm=128 p63.mask=$mask p63.short=32000 p63.long=1600000 p63.med=4000000"
  "$t/pilot.sh" "$root" "$params" N="$img/$ref/N/bzImage" C="$img/late-owner$suffix/C/bzImage" \
    I="$img/wide-owner$suffix/C/bzImage" K="$img/sparse-owner$suffix/C/bzImage" --blocks 4 --timeout 160
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs NC NI NK CI CK IK
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  ;;
 *) exit 2 ;;
esac
