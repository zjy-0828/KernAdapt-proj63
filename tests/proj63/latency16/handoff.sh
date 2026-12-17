#!/bin/bash
# Independent component trials, using the frozen F core as the comparator.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
images=$r/images
core=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,)
export SEPARATE_LINES=1

check_variant() {
 "$t/trials.sh" diag "$1-diag" "$core,$2" 0 protected "${3:-quick}"
}

measure_variant() {
 local flags=()
 if [[ $1 != count-direct && $1 != count-hint ]]; then flags+=(--tiers); fi
 python3 -B "$t/checked.py" "$r/raw/$1-diag" "${flags[@]}"
 "$t/trials.sh" time "$1" "$core,$2" 0
}

pilot() {
 local name=$1 mask=$2 pairs=$3
 shift 3
 local path=$r/$name
 local params="p63.n=512 p63.u=10000 p63.warm=128 p63.mask=$mask p63.short=32000 p63.long=1600000 p63.med=4000000"
 local -a compare
 read -ra compare <<< "$pairs"
 "$t/pilot.sh" "$path" "$params" "$@" --blocks 4 --timeout 160
 python3 -B "$t/stats.py" "$path" "$path-stats" --pairs "${compare[@]}"
 python3 -B "$t/replay.py" "$path" "$path-stats"
 python3 -B "$t/verify_images.py" "$path" >"$path-stats/images.json"
 python3 -B "$t/phases.py" "$path" "$path-phases"
 python3 -B "$t/ledger.py" "$path" "$path-stats"
}

case $1 in
 tag) check_variant guard-tag 53 stress-tier ;;
 precount) check_variant guard-count 54 stress-tier ;;
 build-exit)
  measure_variant guard-tag 53
  measure_variant guard-count 54
  ;;
 exit)
  # Both one- and two-reader conflicts. Include the writer-only controls.
  pilot guard-exit 0x34340 'NF NM NX FM FX MX' N="$images/aligned5/N/bzImage" \
   F="$images/aligned5/C/bzImage" M="$images/guard-tag/C/bzImage" X="$images/guard-count/C/bzImage"
  python3 -B "$t/join_cost.py" "$r/guard-exit" "$r/guard-exit-stats/exit-order.csv"
  ;;
 direct) check_variant count-direct 41 ;;
 hint) check_variant count-hint 42 ;;
 both) check_variant count-both 41,42 stress-tier ;;
 build-count)
  measure_variant count-direct 41
  measure_variant count-hint 42
  measure_variant count-both 41,42
  ;;
 count)
  # 8,9,12 and 16,17,20. Each component alone and together.
  pilot count-cross 0x131300 'FI FJ FK IJ IK JK' F="$images/aligned5/C/bzImage" \
    I="$images/count-direct/C/bzImage" J="$images/count-hint/C/bzImage" K="$images/count-both/C/bzImage"
  python3 -B "$t/join_cost.py" "$r/count-cross" "$r/count-cross-stats/exit-order.csv"
  ;;
 gate) check_variant gate-poll 43,50 stress-tier ;;
 build-gate) measure_variant gate-poll 43,50 ;;
 writers)
  # Match a project-mutex-only build to the same tree with gate polling.
  pilot gate-poll 0xecec0 'NP NS NU PS PU SU' N="$images/aligned5/N/bzImage" \
    P="$images/aligned5/P/bzImage" S="$images/running-handoff/C/bzImage" U="$images/gate-poll/C/bzImage"
  ;;
 spin) check_variant running-handoff 43 stress-tier ;;
 build-spin)
  measure_variant running-handoff 43
  "$t/trials.sh" aged running-handoff-xm "$core,43" 0 1 0
  ;;
 mutex)
  pilot spin-handoff 0x1f 'NP NF NS PF PS FS' N="$images/aligned5/N/bzImage" \
   P="$images/aligned5/P/bzImage" F="$images/aligned5/C/bzImage" S="$images/running-handoff/C/bzImage"
  ;;
 mutex-xm)
  pilot spin-handoff-xm 0xc 'NP NF NS PF PS FS' N="$images/xm5/N/bzImage" \
   P="$images/xm5/P/bzImage" F="$images/xm5/C/bzImage" S="$images/running-handoff-xm/C/bzImage"
  ;;
 *) exit 2 ;;
esac
