#!/usr/bin/env bash
set -eu
p=$(cd "$(dirname "$0")" && pwd)
e="$p/../../../evidence/proj63/2026-12-09-k-factorial"
(cd "$e" && sha256sum -c SHA256SUMS)
tmp=$(mktemp -d)
trap 'rm -r -- "$tmp"' EXIT
tar -xzf "$e/raw.tar.gz" -C "$tmp"
for run in formal proof-study policy-once policy-repeat cost-study; do
  python3 "$p/analyze-next.py" "$tmp/$run" "$tmp/summary-$run"
  for file in boots.csv decision.json; do
    cmp "$tmp/summary-$run/$file" "$e/$run/$file"
  done
done
python3 "$p/factorial.py" "$tmp/summary-formal/boots.csv" | diff -u "$e/formal/factorial.csv" -
python3 "$p/cost-summary.py" "$tmp/cost-study" | diff -u "$e/cost-study/segments.csv" -
