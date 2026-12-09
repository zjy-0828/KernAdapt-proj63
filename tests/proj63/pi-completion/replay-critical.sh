#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
e="$p/../../../evidence/proj63/2026-12-09-critical-path"
work=$(mktemp -d)
trap 'rm -r -- "$work"' EXIT
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xzf "$e/raw.tar.gz" -C "$work"
tar -xzf "$e/service-raw.tar.gz" -C "$work"
python3 "$p/critical-summary.py" "$work/diag" | diff -u "$e/segments.csv" -
python3 "$p/analyze-next.py" "$work/service-run" "$work/result"
for file in boots.csv decision.json; do cmp "$work/result/$file" "$e/service/$file"; done
python3 "$p/owner-window.py" "$work/service-run" | diff -u "$e/service/windows.csv" -
grep -q 'CANCEL_PASS generation=10001 restored=20 unlocked=1 drained=1 next_generation=1' "$work/cancel-run/"*.serial
grep -q PAIR_DONE "$work/pair-run/"*.serial
tar -xzf "$e/clock-raw.tar.gz" -C "$work"
for series in clock settled; do
    python3 "$p/analyze-next.py" "$work/$series" "$work/check-$series"
    for file in boots.csv decision.json; do cmp "$work/check-$series/$file" "$e/$series/$file"; done
    python3 "$p/clock-sensitivity.py" "$work/$series" "$work/check-$series" | diff -u "$e/$series/ratios.csv" -
done
python3 "$p/clock-cost-summary.py" "$work/meter-run" | diff -u "$e/meter.csv" -
