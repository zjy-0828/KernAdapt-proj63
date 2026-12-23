#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/kit"
sha256sum --quiet -c SHA256SUMS
echo "KernAdapt-PI  |  ARM64 functional verification"
cat REVISION
uname -smr
lscpu | grep -E '^Architecture:|^CPU\(s\):|^Vendor ID:'
qemu-system-aarch64 --version | head -1
echo "Linux 6.18 guest  |  TCG  |  6 x Cortex-A72  |  512 MiB"
build=$(cat ../verified-run)
[[ $build == run-* && -d $build/out ]]
(cd "$build/out"; sha256sum -c image.sha256)
case "${1:-verify}" in
 verify)
   (cd "$build/evidence"; sha256sum --quiet -c SHA256SUMS; cat summary.csv)
   ;;
 live)
   d=$(mktemp -d "$PWD/demo-XXXXXXXX")
   ln -s "$PWD/$build/out" "$d/out"
   cp "$build/lock-files.sha256" "$d/"
   echo "Fresh guest boots, logs in $d/evidence"
   bash boot.sh "$d" | tee "$d/output.log"
   ;;
 *) echo 'Usage: bash demo.sh [verify|live]'; exit 2;;
esac
