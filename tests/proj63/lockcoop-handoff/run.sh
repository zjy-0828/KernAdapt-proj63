#!/bin/bash
# SPDX-License-Identifier: MIT
# Apply the experiment only to a private copy. The K0-K5 freeze pins both
# the BPF source and the exact launcher / replay code, including PID 1.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
repo=$(realpath "$here/../../..")
cd "$repo"
case ${1:-verify} in
    verify|test|stage|tcg|kvm) op=${1:-verify} ;;
    *) echo 'Usage: bash run.sh [verify|test|stage|tcg|kvm] [new directory]' >&2; exit 2 ;;
esac
if [[ $op == verify || $op == test ]]; then
    out=$(mktemp -d)
    trap 'rm -rf -- "$out"' EXIT
else
    out=$(realpath -m "${2:-$repo/results/handoff-$(date -u +%Y%m%dT%H%M%SZ)}")
    mkdir -p "$(dirname "$out")"
    mkdir "$out"
fi
tree=$out/source
src=src/lockcoop/src/sched_ext
t=tests/proj63/kernadapt-cooperation
mkdir -p "$tree/$src" "$tree/$t" "$tree/tests/proj63/latency16"
cp -r "$src/include" "$src"/scx_lockcoop{,.bpf}.c "$tree/$src/"
cp "$t"/{actions.py,archive.py,guest.py,init,loader.sh,pack.sh,raw.py,receipt.py,stream.py} "$tree/$t/"
cp tests/proj63/latency16/{boot,independent}.py "$tree/tests/proj63/latency16/"
for diff in "$here"/0*.patch; do
    patch --batch --forward --silent --fuzz=0 -d "$tree" -p1 < "$diff"
done
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$tree/$t"
case $op in
    stage) echo "$tree"; exit 0 ;;
    test|verify)
        python3 -B "$here/test_handoff.py"
        if [[ $op == verify ]]; then
            python3 -B "$here/verify.py" "$out" "${2:-}"
        fi
        exit 0 ;;
esac
flags=()
if [[ $op == tcg ]]; then
    flags+=(--tcg)
    : "${KA_MAIN_CPU:?Set the QEMU main CPU}" "${KA_CPUS:?Set six separate vCPU pins}"
else
    python3 -B "$t/preflight.py" --out "$out/host.json" --pins > "$out/pins"
    read -r KA_MAIN_CPU KA_CPUS < "$out/pins"
    export KA_MAIN_CPU KA_CPUS
fi
export KA_LAB="$out/build"
unset KA_PLAIN
echo "Writing a new $op experiment to $out"
bash "$t/kernel.sh" measure
bash "$tree/$t/loader.sh" measure
bash "$tree/$t/pack.sh" measure
python3 -B "$here/handoff.py" "$out/boots" "${flags[@]}" --csv "$out/boots.csv"
