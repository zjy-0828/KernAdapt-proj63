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
 build) python3 -B "$t/checked.py" "$r/raw/idle-assist-diag" --tiers
  "$t/trials.sh" time idle-assist "$series,39" 3 ;;
 check-chain) "$t/trials.sh" diag chain-assist-diag "$series,39,40" 3 protected stress-tier ;;
 build-chain) python3 -B "$t/checked.py" "$r/raw/chain-assist-diag" --tiers
  "$t/trials.sh" time chain-assist "$series,39,40" 3 ;;
 pilot|pilot-chain)
  root="$r/idle-assist-pilot"
  arms=(F="$images/aligned5/C/bzImage" L="$images/aligned5-service/C/bzImage" Q="$images/idle-assist/C/bzImage")
  pairs=(NF NL NQ FL FQ LQ)
  if [[ $1 == pilot-chain ]]; then
   root="$r/chain-assist-pilot"
   arms=(L="$images/aligned5-service/C/bzImage" Q="$images/idle-assist/C/bzImage" T="$images/chain-assist/C/bzImage")
   pairs=(NL NQ NT LQ LT QT)
  fi
  params='p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xf121200 p63.short=320000 p63.long=1600000 p63.med=4000000'
  "$t/pilot.sh" "$root" "$params" N="$images/aligned5/N/bzImage" \
   "${arms[@]}" --blocks 4 --timeout 180
  python3 -B "$t/stats.py" "$root" "$root-stats" --pairs "${pairs[@]}"
  python3 -B "$t/replay.py" "$root" "$root-stats"
  python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
  python3 -B "$t/phases.py" "$root" "$root-phases"
  python3 -B "$t/ledger.py" "$root" "$root-stats"
  python3 -B "$t/join_cost.py" "$root" "$root-stats/exit-order.csv"
  ;;
 *) exit 2 ;;
esac
