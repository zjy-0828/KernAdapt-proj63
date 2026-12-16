#!/bin/bash
# Check both direct guard and active service chains before timing #39.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
images=$r/images
series=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,)
export SEPARATE_LINES=1
case $1 in
 check) "$t/trials.sh" diag idle-assist-diag "$series,39" 3 protected stress-tier ;;
 build) "$t/trials.sh" time idle-assist "$series,39" 3 ;;
 pilot)
  root="$r/idle-assist-pilot"
  params='p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xf121200 p63.short=320000 p63.long=1600000 p63.med=4000000'
  python3 -B "$t/series.py" "$root" "$params" N="$images/separate/N/bzImage" \
   F="$images/notify/C/bzImage" L="$images/notify-service/C/bzImage" \
   Q="$images/idle-assist/C/bzImage" --blocks 4 --timeout 180
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs NF NL NQ FL FQ LQ
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  ;;
 *) exit 2 ;;
esac
