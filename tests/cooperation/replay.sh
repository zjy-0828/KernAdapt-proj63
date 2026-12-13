#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
log=log/cooperation
dir=tests/cooperation
(cd "$log" && sha256sum --strict --quiet -c SHA256SUMS)
python3 -B "$dir/validate-lifecycle.py" --synthetic
for file in clean-c current-c-lifecycle; do
    python3 -B "$dir/validate-lifecycle.py" --serial "$log/$file.serial"
done
for file in clean-c-workload current-c-workload; do
    python3 -B "$dir/validate-reader-workload.py" "$log/$file.serial"
done
for file in original-clean-c candidate-kprobe candidate-fentry candidate-tracefs; do
    if python3 -B "$dir/validate-lifecycle.py" --serial "$log/$file.serial"; then
        echo "Unexpected lifecycle success: $file" >&2; exit 1
    fi
done
for file in workload-typed-only workload-rwsem-mttcg; do
    if python3 -B "$dir/validate-reader-workload.py" "$log/$file.serial"; then
        echo "Unexpected workload success: $file" >&2; exit 1
    fi
done

python3 -B tests/regression/coop_witness.py
(cd log/cooperation-legacy-matrix && sha256sum --check --quiet --strict SHA256SUMS)
python3 -B tests/cooperation/validate-legacy-matrix.py . log/cooperation-legacy-matrix
python3 -B tests/cooperation/cancel/audit.py log/cooperation/cancel/plain.serial
(cd log/cooperation && sha256sum --check --strict --quiet -c CANCEL-SHA256SUMS)
python3 -B tests/cooperation/validate-cancel-online.py log/cooperation/cancel-sleep-pass.serial
python3 -B tests/cooperation/cancel/audit.py log/cooperation/cancel-sleep-pass.serial --ext 1
for bad in cancel-runnable-timeout cancel-input-echo-rejected; do
    if python3 -B tests/cooperation/validate-cancel-online.py "log/cooperation/$bad.serial"; then
        echo "unexpected acceptance: $bad" >&2
        exit 1
    fi
done

(cd log/cooperation-cancel-prototype && sha256sum --check --quiet --strict SHA256SUMS)
python3 -B tests/cooperation/replay-guard.py
python3 -B tests/cooperation/test-guard-grant.py
