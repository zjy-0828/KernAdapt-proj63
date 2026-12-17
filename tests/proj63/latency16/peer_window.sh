#!/bin/bash
# Timing images omit the handshakes that extend the diagnostic windows.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
img=$r/images
core=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,)
export SEPARATE_LINES=1
case $1 in
 check|check-eager|build|build-eager)
  label=running-peer
  suffix=46,51
  if [[ $1 == *-eager ]]; then label=eager-peer; suffix=52; fi
  if [[ $1 == check* ]]; then
   "$t/trials.sh" diag "$label-diag" "$core,39,45,$suffix" 3 protected stress-tier
  else
   python3 -B "$t/checked.py" "$r/raw/$label-diag" --tiers
   "$t/trials.sh" time "$label" "$core,39,45,$suffix" 3
  fi
  ;;
 compare|ordinary)
  root="$r/peer-window"
  params='idle=poll p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xf121200 p63.short=1600000 p63.long=4800000 p63.med=12000000'
  if [[ $1 == ordinary ]]; then
   root="$r/peer-default"
   params='p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xf121200 p63.short=320000 p63.long=1600000 p63.med=4000000'
  fi
  "$t/pilot.sh" "$root" "$params" N="$img/aligned5/N/bzImage" \
   D="$img/late-assist/C/bzImage" Y="$img/running-peer/C/bzImage" \
   Z="$img/eager-peer/C/bzImage" --blocks 4 --timeout 290
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs ND NY NZ DY DZ YZ
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  python3 -B "$t/join_cost.py" "$root" "$root-stats/exit-order.csv"
  ;;
 *) exit 2 ;;
esac
