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
  python3 -B "$t/checked.py" "$r/raw/current-assist-diag" --tiers
  "$t/trials.sh" time current-assist "$core,39,45" 3
  ;;
 check-late) "$t/trials.sh" diag late-assist-diag "$core,39,45,46" 3 protected stress-tier ;;
 check-sample) "$t/trials.sh" diag sample-assist-diag "$core,39,45,47" 3 protected stress-tier ;;
 build-late|build-sample)
  label=${1#build-}
  suffix=46
  if [[ $label == sample ]]; then suffix=47;fi
  python3 -B "$t/checked.py" "$r/raw/$label-assist-diag" --tiers
  "$t/trials.sh" time "$label-assist" "$core,39,45,$suffix" 3
  ;;
 pilot)
  # Evaluate the two peer checks against #45 and a native anchor.
  # Keep both one-sided placements. Do not collapse dual interference
  # with the ordinarily unassisted or single-interferer cases.
  root="$r/dispatch-compare"
  img="$r/images"
  params='idle=poll p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xc120000 p63.short=1600000 p63.long=4800000 p63.med=12000000'
  "$t/pilot.sh" "$root" "$params" N="$img/aligned5/N/bzImage" \
    V="$img/current-assist/C/bzImage" D="$img/late-assist/C/bzImage" \
    W="$img/sample-assist/C/bzImage" --blocks 4 --timeout 220
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs NV ND NW VD VW DW
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  python3 -B "$t/join_cost.py" "$root" "$root-stats/exit-order.csv"
  ;;
 *) exit 2 ;;
esac
