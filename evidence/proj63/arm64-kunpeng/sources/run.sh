#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export LC_ALL=C
sha256sum --quiet -c SHA256SUMS
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 22.04 && $(uname -m) == aarch64 && $(gcc -dumpmachine) == aarch64-linux-gnu ]] || { echo 'Cloud run requires native Ubuntu 22.04 ARM64'; exit 2; }
unset CROSS_COMPILE ARCH
for x in make gcc bc bison flex perl patch xz python3 qemu-system-aarch64 file; do command -v "$x"; done
[[ $(df -Pk . | awk 'END{print $4}') -gt 12582912 ]] || { echo 'Need 12 GiB free'; exit 2; }
d=$(mktemp -d "$PWD/run-$(date -u +%Y%m%dT%H%M%SZ)-XXXX")
e=$d/evidence
mkdir "$e"
finish(){
 status=$?
 trap - EXIT
 echo "$status" > "$e/status"
 date -u > "$e/end.utc"
 if [[ -d $d/out ]]; then cp "$d/out/.config" "$e/" 2>/dev/null || :; fi
 (cd "$e"; find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
 tar -C "$d" -czf "$d.tgz" evidence
 sha256sum "${d##*/}.tgz" > "$d.tgz.sha256"
 echo "Evidence: $d.tgz (exit $status)"
 exit "$status"
}
trap finish EXIT
cp SHA256SUMS "$e/inputs.sha256"
cp judge.py REVISION "$e/"
{
 date -u; uname -srm; cat /etc/os-release; lscpu; free -h; df -h .; nproc
 systemd-detect-virt || :
 if [[ -r /dev/kvm && -w /dev/kvm ]]; then echo 'KVM device accessible (unused)'; else echo 'KVM unavailable (unused)'; fi
 gcc --version; qemu-system-aarch64 --version
 echo "native ARM64 build; QEMU TCG functional tests; jobs=${JOBS:-6}"
} > "$e/host.txt"
export LINUX_TAR="${LINUX_TAR:-$PWD/linux-6.18.tar.xz}"
if [[ ! -f $LINUX_TAR ]]; then
 curl --retry 3 -fL https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.tar.xz -o "$d/download"
 echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $d/download" | sha256sum -c -
 export LINUX_TAR="$d/download"
fi
bash build.sh "$d" 2>&1 | tee "$e/build.log"
file "$d/out/ka-init" "$d/out/arch/arm64/boot/Image" | tee "$e/arch.txt"
bash boot.sh "$d" 2>&1 | tee "$e/boot.log"
