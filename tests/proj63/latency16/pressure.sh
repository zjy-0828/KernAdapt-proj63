#!/bin/bash
# Two lower classes and three active, higher priority workers on separate CPUs.
# Use diagnostic guests only. The p63.n rows are disjoint from the pressure test.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
test "$#" = 5 || { echo "usage: pressure.sh NAME N_SNAPSHOT P_SNAPSHOT BEFORE AFTER" >&2; exit 2; }
for label in "$@"; do [[ $label =~ ^[a-zA-Z0-9-]+$ ]]; done
d=$r/$1
python3 -B "$t/series.py" "$d" 'p63.tiers=1 p63.n=8 p63.u=16 p63.warm=2 p63.mask=0x2' \
  "N=$r/images/$2/N/bzImage" "P=$r/images/$3/P/bzImage" \
  "D=$r/images/$4/C/bzImage" "T=$r/images/$5/C/bzImage" --blocks 4 --timeout 80
python3 -B "$t/tiers.py" "$d" --require T
