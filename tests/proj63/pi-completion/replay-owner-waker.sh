#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
e="$p/../../../evidence/proj63/2026-12-09-owner-waker"
(cd "$e" && sha256sum -c SHA256SUMS)
tmp=$(mktemp -d)
trap 'rm -r -- "$tmp"' EXIT
tar -xzf "$e/raw.tar.gz" -C "$tmp"
for run in formal combined; do
 python3 "$p/analyze-next.py" "$tmp/$run" "$tmp/result-$run"
 for name in boots.csv decision.json; do cmp "$tmp/result-$run/$name" "$e/$run/$name"; done
 python3 "$p/owner-window.py" "$tmp/$run" | diff -u "$e/$run/windows.csv" -
done
grep -q 'OWNER_COUNTS direct=0 lookup=128' "$tmp/count-end/01-1-A.serial"
grep -q 'OWNER_COUNTS direct=128 lookup=0' "$tmp/count-end/01-2-1.serial"
