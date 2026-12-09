#!/usr/bin/env bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/../../.." && pwd)
e="$repo/evidence/proj63/2026-12-09-completion"
out=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xf "$e/boots.tar.gz" -C "$out"
python3 "$repo/tests/proj63/pi-completion/analyze.py" "$out/formal" "$out/metrics"
diff -ru "$e/metrics" "$out/metrics"
printf '复算完成 %s\n' "$out"
