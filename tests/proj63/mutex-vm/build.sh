#!/usr/bin/env bash
# Build a disposable x86_64 guest; never install a kernel or a module on WSL.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
lab=$(realpath -m "${1:?usage: build.sh LAB baseline | LAB off/on TEAM.patch}")
variant=${2:?choose baseline/off/on}
team=''
case "$variant" in
    baseline) [[ $# == 2 ]] || exit 2 ;;
    off|on) team=$(realpath "${3:?supply the team implementation patch}"); [[ $# == 3 && -s $team ]] || exit 2 ;;
    *) echo "Unknown variant: $variant" >&2; exit 2 ;;
esac
# Kernel archive comes from the v6.18 release, commit 7d0a66e4bb9081d75c82ec4957c50034cb0ea449.
digest=9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b
mkdir -p "$lab/cache"
archive="$lab/cache/linux-6.18.tar.xz"
# Serialize changes to the shared staged source/cache and out dirs.
exec 9>"$lab/.build.lock"
flock 9
if [[ ! -f $archive ]]; then
    curl -fLsS --retry 3 https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.tar.xz -o "$archive.part"
    echo "$digest  $archive.part" | sha256sum --check
    mv "$archive.part" "$archive"
fi
echo "$digest  $archive" | sha256sum --check
# Both off and on use byte-identical fixture and team sources.
inputs=("$here/fixture-build.patch" "$here/proj63_fixture.c")
[[ -z $team ]] || inputs+=("$team")
source_id=$(cat "${inputs[@]}" | sha256sum | cut -c1-20)
src="$lab/src-$source_id"
out="$lab/build-$variant"
if [[ ! -d $src ]]; then
    stage=$(mktemp -d "$lab/src-staging.XXXXXX")
    tar -xJf "$archive" -C "$stage" --strip-components=1
    if [[ -n $team ]]; then patch --batch --fuzz=0 -d "$stage" -p1 < "$team"; fi
    patch --batch --fuzz=0 -d "$stage" -p1 < "$here/fixture-build.patch"
    cp "$here/proj63_fixture.c" "$stage/kernel/locking/"
    mv -T "$stage" "$src"
fi
mkdir -p "$out"
# A Kbuild output belongs to a specific source. Never reuse stale objects.
if [[ -f $out/proj63-source && $(cat "$out/proj63-source") != "$source_id" ]]; then
    echo "Changed sources: choose a fresh LAB or move $out aside before rebuilding." >&2
    exit 2
fi
echo "$source_id" > "$out/proj63-source"
cc=${CC:-gcc}
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
kmake=(make --no-print-directory -C "$src" O="$out" ARCH=x86_64 CC="$cc")
cp "$here/guest.config" "$out/fixture.fragment"
if [[ $variant == on ]]; then
    echo 'CONFIG_PROJ63_MUTEX_PI=y' >>"$out/fixture.fragment"
elif [[ $variant == off ]]; then
    echo '# CONFIG_PROJ63_MUTEX_PI is not set' >>"$out/fixture.fragment"
fi
"${kmake[@]}" KCONFIG_ALLCONFIG="$out/fixture.fragment" allnoconfig
for option in 64BIT SMP RT_MUTEXES PREEMPT PROJ63_MUTEX_VM_TEST SERIAL_8250_CONSOLE BLK_DEV_INITRD; do
    grep -qx "CONFIG_$option=y" "$out/.config" || { echo "missing $option" >&2; exit 1; }
done
if grep -Eq '^CONFIG_(PREEMPT_RT|SCHED_CLASS_EXT|SCHED_PROXY_EXEC)=y' "$out/.config"; then
    echo "Invalid baseline config" >&2; exit 1
fi
case "$variant" in
    off) grep -qx '# CONFIG_PROJ63_MUTEX_PI is not set' "$out/.config" ;;
    on) grep -qx 'CONFIG_PROJ63_MUTEX_PI=y' "$out/.config" ;;
esac
"${kmake[@]}" -j"${JOBS:-8}" bzImage
busybox=$(realpath "${BUSYBOX:-$(command -v busybox)}")
if readelf -l "$busybox" | grep 'Requesting program interpreter' >/dev/null; then
    echo "Provide a static BUSYBOX for the initramfs" >&2; exit 1
fi
cat > "$out/initramfs.list" <<LIST
dir /bin 0755 0 0
dir /dev 0755 0 0
dir /proc 0755 0 0
dir /sys 0755 0 0
nod /dev/console 0600 0 0 c 5 1
nod /dev/null 0666 0 0 c 1 3
file /bin/busybox $busybox 0755 0 0
file /init $here/guest-init 0755 0 0
LIST
"$out/usr/gen_init_cpio" -t 0 "$out/initramfs.list" > "$out/initramfs.cpio"
(cd "$out" && sha256sum .config arch/x86/boot/bzImage initramfs.cpio > image.sha256)
cat "$out/image.sha256"
printf 'Built %s using %s\n' "$out" "$src"
