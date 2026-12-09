#!/usr/bin/env bash
set -eu
repo=$(cd "$(dirname "$0")/../../.." && pwd)
e="$repo/evidence/proj63/2026-12-09-completion-next"
out=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xf "$e/raw.tar.gz" -C "$out"
for pair in formal:first followup:second; do
    name=${pair%:*}; result=${pair#*:}
    python3 "$repo/tests/proj63/pi-completion/analyze-next.py" "$out/$name" "$out/$result"
    diff -ru "$e/$result" "$out/$result"
done
printf '已复算 %s\n' "$out"
