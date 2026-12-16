#!/bin/bash
# Recompute cross-role costs only after the main direct-wait statistics.
set -euo pipefail
r=results/dec16
t=tests/proj63/latency16
e=evidence/proj63/2026-12-16-latency
name=$1
[[ "$name" =~ ^[a-zA-Z0-9-]+$ ]]
dest="$e/$name"
mkdir -p "$dest"
run="$r/${name}12"
aux=()
if grep -q 'P63DONE id=20 ' "$run/01-N/serial.log"; then
 taskset -c 28,30 python3 -B "$t/reader_cost.py" "$run" "$run-readers" >"$run-readers.record"
 aux=(--readers "$run-readers")
 for f in pairs levels boots;do
  sed 's/\r$//' "$run-readers/$f.csv" >"$dest/readers-$f.csv"
 done
fi
taskset -c 28,30 python3 -B "$t/ledger.py" "$run" "$dest" "${aux[@]}" |tee "$dest/role-review.txt"
