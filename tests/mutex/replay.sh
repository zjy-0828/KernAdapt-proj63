#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
ev=evidence/proj63/2026-12-06-mutex-chain
(cd "$ev" && sha256sum --strict --quiet -c SHA256SUMS)
d=$(mktemp -d -t proj63-mutex.XXXXXXXX)
echo "Replay scratch: $d"
tar -xzf "$ev/measurement.tar.gz" --no-same-owner -C "$d"
python3 -B tests/proj63/mutex-vm/analyze.py "$d/measurement"
for t in summary.csv samples.csv boots.csv; do cmp "$ev/$t" "$d/measurement/$t"; done
