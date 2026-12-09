#!/usr/bin/env bash
set -eu
p=$(cd "$(dirname "$0")" && pwd)
e="$p/../../../evidence/proj63/2026-12-09-k-handoff"
(cd "$e" && sha256sum -c SHA256SUMS)
tmp=$(mktemp -d); trap 'rm -r -- "$tmp"' EXIT
tar -xzf "$e/raw.tar.gz" -C "$tmp"
mkdir "$tmp/out"
for run in formal safe-run profile-run; do
    python3 "$p/analyze-next.py" "$tmp/$run" "$tmp/out/$run"
    cmp "$tmp/out/$run/decision.json" "$e/$run/decision.json"
    cmp "$tmp/out/$run/boots.csv" "$e/$run/boots.csv"
done
python3 "$p/handoff-results.py" "$tmp/out" | diff -u "$e/ratios.csv" -
for log in "$tmp/cancel-run/"*.serial; do
    grep -q 'CANCEL_PASS generation=10001 restored=20 unlocked=1 drained=1 next_generation=1' "$log"
done
