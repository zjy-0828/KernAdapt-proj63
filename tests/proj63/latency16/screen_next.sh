#!/bin/bash
# Run each stage once on the same host, outside the main cold-boot series.
# Keep the pre-study gate checks separate from these exploratory contrasts.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
images=$r/images
export SEPARATE_LINES=1
base=01,02,03,04,05,08,09,10,11,12,13,14,16,17,20,21,22,23,25,30,31,32,33
phase=$1

pilot() {
 local name=$1 params=$2
 shift 2
 local root=$r/$name
 local a=${1%%=*} b=${2%%=*} c=${3%%=*} d=${4%%=*}
 python3 -B "$t/series.py" "$root" "$params" "$@" --blocks 4 --timeout 180
 python3 -B "$t/stats.py" "$root" "$root-stats" --pairs "$a$b" "$a$c" "$a$d" "$b$c" "$b$d" "$c$d"
 python3 -B "$t/replay.py" "$root" "$root-stats"
 python3 -B "$t/verify_images.py" "$root" >"$root-stats/images.json"
}

case $phase in
 align)
  "$t/trials.sh" aligned separate
  ;;
 base)
  "$t/trials.sh" diag current-diag "$base" 3 protected stress-tier
  "$t/trials.sh" time current "$base" 0
  "$t/trials.sh" time current-service "$base" 3
  ;;
 partner)
  "$t/trials.sh" diag partner-diag "$base,35" 3 protected
  "$t/trials.sh" time partner-service "$base,35" 3
  ;;
 spacing)
  "$t/trials.sh" diag spaced-diag "$base,34" 3 protected
  "$t/trials.sh" time spaced "$base,34" 0
  "$t/trials.sh" time spaced-service "$base,34" 3
  ;;
 wake)
  "$t/trials.sh" diag notify-diag "$base,36" 0 protected
  "$t/trials.sh" time notify "$base,36" 0
  "$t/trials.sh" time count-poll "$base,28" 0
  ;;
 release)
  pilot release1 'p63.n=1024 p63.u=10000 p63.warm=256 p63.mask=0x30300 p63.short=320000 p63.long=1600000 p63.med=4000000' \
    N="$images/separate/N/bzImage" F="$images/current/C/bzImage" \
    D="$images/notify/C/bzImage" T="$images/count-poll/C/bzImage"
  python3 -B "$t/phases.py" "$r/release1" "$r/release1-phases"
  ;;
 layout)
  pilot layout1 'p63.n=512 p63.u=10000 p63.warm=128 p63.mask=0x3c3c6 p63.short=32000 p63.long=320000 p63.med=1500000' \
    N="$images/apic1/N/bzImage" P="$images/apic1/P/bzImage" \
    G="$images/separate/N/bzImage" H="$images/separate/P/bzImage"
  ;;
 reader)
  pilot readers1 'p63.n=1024 p63.u=10000 p63.warm=256 p63.mask=0x3c3c0 p63.short=32000 p63.long=320000 p63.med=1500000' \
    N="$images/separate/N/bzImage" P="$images/separate/P/bzImage" \
    F="$images/current/C/bzImage" S="$images/spaced/C/bzImage"
  ;;
 dispatch)
  pilot dispatch1 'p63.n=512 p63.u=10000 p63.warm=128 p63.mask=0xf121200 p63.short=320000 p63.long=960000 p63.med=2400000' \
    N="$images/separate/N/bzImage" U="$images/current-service/C/bzImage" \
    D="$images/partner-service/C/bzImage" S="$images/spaced-service/C/bzImage"
  ;;
 writers)
  pilot writers1 'p63.n=256 p63.u=10000 p63.warm=64 p63.mask=0xf004040c p63.short=320000 p63.long=1600000 p63.med=4000000' \
    N="$images/xm1/N/bzImage" P="$images/xm1/P/bzImage" \
    C="$images/xm1/C/bzImage" F="$images/xm1-final/C/bzImage"
  ;;
 *) exit 2 ;;
esac
