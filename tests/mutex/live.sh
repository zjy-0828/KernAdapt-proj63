#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
lab=${MUTEX_LAB:?set MUTEX_LAB to a lab with matching build-off and build-on}
out=$(mktemp -d -t proj63-mutex-live.XXXXXXXX)
echo "Live output: $out"
exec python3 -B tests/proj63/mutex-vm/run.py --lab "$lab" --out "$out/measurement" --pairs 1 --accel tcg --team --chain
