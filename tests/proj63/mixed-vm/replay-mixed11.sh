#!/usr/bin/env bash
# Offline validation only. Never run QEMU or modify the measured evidence.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../../.." && pwd)
ev="$repo/evidence/proj63/2026-12-12-mixed11"
(cd "$ev" && sha256sum --check SHA256SUMS)
out=$(mktemp -d); mkdir "$out/replay" "$out/negative"
for name in 11.config run.json 01-11.json 01-11.serial.txt; do cp "$ev/$name" "$out/replay/"; done
python3 -B "$here/measurement.py" --out "$out/replay" --replay
for name in summary.csv actions.csv snapshots.csv; do cmp "$ev/$name" "$out/replay/$name"; done
python3 -B "$here/test_measurement.py" --pilot "$ev" --scratch "$out/negative"
printf 'Mixed 11 evidence replay passed; scratch: %s\n' "$out"
