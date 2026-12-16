#!/bin/bash
# Optional experiments separate from the selected unassisted/assisted pair.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
images=$r/images
series=$(cut -c1-2 kernel/patches/latency16/series|paste -sd,)
export SEPARATE_LINES=1

trace_guest() {
 local profile=$1
 # No trace probes enter a timed study. Both case IDs have one X and M0.
 python3 -B "$t/boot.py" "$images/$profile/C/bzImage" "$r/raw/$profile" \
   "p63.n=64 p63.u=10000 p63.warm=8 p63.mask=0x40400 p63.short=1600000 p63.long=4800000 p63.med=10000000" --timeout 110
}

pilot() {
 local profile=$1
 shift
 local root=$r/$profile
 local params='p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0x40400 p63.short=1600000 p63.long=4800000 p63.med=10000000'
 python3 -B "$t/series.py" "$root" "$params" "$@" --blocks 4 --timeout 180
 python3 -B "$t/stats.py" "$root" "$root-stats" --pairs NF NR NA FR FA RA
 python3 -B "$t/replay.py" "$root" "$root-stats"
 python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
 python3 -B "$t/phases.py" "$root" "$root-phases"
 python3 -B "$t/ledger.py" "$root" "$root-stats"
}

case $1 in
 regression)
  "$t/trials.sh" diag notify-cancel "$series" 0 protected
  ;;
 probe)
  "$t/trials.sh" aged trace-give p0 0 1 1
  "$t/trials.sh" aged trace-wake 37 0 1 1
  "$t/trials.sh" aged trace-flush "$series,37" 0 1 1
  "$t/trials.sh" aged trace-once "$series,37,38" 1 1 1
  ;;
 events)
  exec 8>>"$r/series.lock"
  flock 8
  for arm in give wake flush once;do trace_guest "trace-$arm"; done
  python3 -B "$t/grant_trace.py" "$r/trace-credits" "$r"/raw/trace-{give,wake,flush,once}
  ;;
 check)
  "$t/trials.sh" diag aged-diag "$series,37,38" 0 protected stress-tier
  ;;
 build)
  "$t/trials.sh" aged aged-xm "$series,37,38" 1 1 0
  "$t/trials.sh" aged aged-normal "$series,37,38" 1 0 0
  "$t/trials.sh" aged flush-xm "$series,37" 0 1 0
  "$t/trials.sh" aged flush-normal "$series,37" 0 0 0
  ;;
 with-m)
  pilot aged-m N="$images/xm1/N/bzImage" F="$images/xm1-final/C/bzImage" \
    R="$images/flush-xm/C/bzImage" A="$images/aged-xm/C/bzImage"
  ;;
 no-m)
  pilot aged-no-m N="$images/separate/N/bzImage" F="$images/notify/C/bzImage" \
    R="$images/flush-normal/C/bzImage" A="$images/aged-normal/C/bzImage"
  ;;
 *) exit 2 ;;
esac
