#!/usr/bin/env bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/../../.." && pwd)
e="$repo/evidence/proj63/2026-12-09-completion-progress"
out=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xf "$e/raw.tar.gz" -C "$out"
for pair in formal:first verified:second; do
  d=${pair%:*}; m=${pair#*:}
  python3 "$repo/tests/proj63/pi-completion/analyze-next.py" "$out/$d" "$out/$m"
  diff -ru "$out/$m" "$e/$m"
done
echo "复算完成 $out"
