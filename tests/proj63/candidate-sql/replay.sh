#!/usr/bin/env bash
# Recompute both accepted and failed historical outcomes from immutable inputs.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
e="$repo/evidence/proj63/2026-12-08-candidate-sql"
out=${1:-$(mktemp -d)}
mkdir -p "$out"
test ! -e "$out/raw"
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
python3 "$here/unpack.py" "$e" "$out/raw"
for src in "$out"/raw/*/plan.json; do
    study=$(basename "$(dirname "$src")")
    if [[ "$study" == control ]]; then
        python3 "$e/../2026-12-07-phase4-sql/replay.py" "$out/raw/control" > "$out/control.csv"
        cmp "$e/control.csv" "$out/control.csv"
        continue
    fi
    want=$(python3 -c 'import json,sys; from pathlib import Path; p=Path(sys.argv[1]); print(1 if json.loads((p/"failures.json").read_text()) else 2 if json.loads((p/"incomplete.json").read_text()) else 0)' "$e/derived/$study")
    rc=0
    python3 "$here/study.py" replay "$out/raw/$study" "$out/$study" || rc=$?
    [[ $rc == "$want" ]]
    cmp "$out/$study/boots.csv" "$e/derived/$study/boots.csv"
    cmp "$out/$study/incomplete.json" "$e/derived/$study/incomplete.json"
    cmp "$out/$study/failures.json" "$e/derived/$study/failures.json"
    echo "$study: verified recorded outcomes; rejected boots $(cat "$out/$study/failures.json")"
done
echo "Recomputed evidence retained at $out"
