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
