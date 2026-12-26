#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
sha256sum --strict --quiet -c evidence/log/SHA256SUMS
(cd evidence/log/performance/warm256/original-package && sha256sum --strict --quiet -c SHA256SUMS)
(cd evidence/proj63/2026-12-07-phase3-four-mode && sha256sum --strict --quiet -c SHA256SUMS)
python3 -B tests/regression/current.py
python3 -B tests/rwsem/check-live.py evidence/log/rwsem/cold-on/serial.txt
python3 -B tests/performance/replay-warm256.py
bash tests/performance/replay-placement.sh
python3 -B tests/regression/negative.py
echo 'Current cold-boot evidence and historical paired designs verified.'
python3 -B tests/regression/links.py
python3 -B tests/regression/design_figures.py
