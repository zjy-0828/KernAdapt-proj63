#!/bin/bash
# By design these two instrumented boots do not enter timing statistics.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
core=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,)
export SEPARATE_LINES=1

case $1 in
 probe)
  "$t/trials.sh" dispatch dispatch-base "$core,39"
  "$t/trials.sh" dispatch dispatch-curr "$core,39,45"
  ;;
 events)
  exec 8>>"$r/series.lock"
  flock 8
  for name in dispatch-base dispatch-curr; do
   python3 -B "$t/boot.py" "$r/images/$name/C/bzImage" "$r/raw/$name" \
    'idle=poll p63.n=768 p63.u=10000 p63.warm=128 p63.mask=0xc120000 p63.short=1600000 p63.long=4800000 p63.med=12000000' --timeout 300
  done
  python3 -B "$t/dispatch_stats.py" "$r/raw/dispatch-"{base,curr} >"$r/dispatch-counts.csv"
  python3 -B "$t/dispatch_stats.py" --detail "$r/raw/dispatch-"{base,curr} >"$r/dispatch-rows.csv"
  ;;
 check) "$t/trials.sh" diag current-assist-diag "$core,39,45" 3 protected stress-tier ;;
 build)
  test -s "$r/raw/current-assist-diag/checked.json"
  "$t/trials.sh" time current-assist "$core,39,45" 3
  ;;
 *) exit 2 ;;
esac
