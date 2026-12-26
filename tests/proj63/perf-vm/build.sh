#!/usr/bin/env bash
# Five images share one source tree and fixture. The four planned comparisons
# each vary one switch while retaining identical initrd and debug settings.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
archive=$(realpath "${1:?usage: build.sh LINUX_6.18_ARCHIVE FRESH_LAB}")
lab=$(realpath -m "${2:?supply a new lab}")
[[ $# = 2 && ! -e $lab/source ]] || exit 2
digest=9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b
printf '%s  %s\n' "$digest" "$archive" | sha256sum -c
busybox=$(realpath "${BUSYBOX:-$(command -v busybox)}")
if readelf -l "$busybox" | grep -q 'Requesting program interpreter'; then exit 2; fi
src=$lab/source
patchdir=$here/../../../kernel/patches/proj63
mkdir -p "$src"
tar -xf "$archive" -C "$src" --strip-components=1
patches=(ordinary-mutex-pi ordinary-rwsem-pi thread-rwlock-pi reader-group/reader-group)
for p in "${patches[@]:0:2}"; do
    patch --batch --forward --fuzz=0 -d "$src" -p1 < "$patchdir/$p.patch"
done
# The two opt-in patches both append at the same end of Kconfig.locks.
# Apply them independently to their exact shared parent, then append the
# verified reader-only Kconfig suffix to the rwlock version.
shadow=$lab/reader-overlay
mkdir -p "$shadow/kernel/locking"
cp "$src/kernel/Kconfig.locks" "$shadow/kernel/Kconfig.locks"
patch --batch --forward --fuzz=0 -d "$shadow" -p1 < "$patchdir/reader-group/reader-group.patch"
parent_bytes=$(wc -c < "$src/kernel/Kconfig.locks")
cmp -n "$parent_bytes" "$src/kernel/Kconfig.locks" "$shadow/kernel/Kconfig.locks"
patch --batch --forward --fuzz=0 -d "$src" -p1 < "$patchdir/thread-rwlock-pi.patch"
tail -c "+$((parent_bytes+1))" "$shadow/kernel/Kconfig.locks" >> "$src/kernel/Kconfig.locks"
cp "$shadow/kernel/locking/"* "$src/kernel/locking/"
install -m644 "$here/fixture.c" "$src/kernel/locking/proj63_perf_fixture.c"
echo 'obj-y += proj63_perf_fixture.o' >> "$src/kernel/locking/Makefile"
source_id=$({
    echo "$digest"
    for p in "${patches[@]}"; do sha256sum "$patchdir/$p.patch" | cut -d' ' -f1; done
    sha256sum "$here/build.sh" "$here/fixture.c" | cut -d' ' -f1
} | sha256sum | cut -d' ' -f1)
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
for arm in base mutex rwsem rwlock group; do
    out=$lab/build-$arm
    mkdir "$out"
    sed '/CONFIG_PROJ63_MUTEX_VM_TEST/d; /CONFIG_PROVE_LOCKING/d; /CONFIG_DEBUG_.*MUTEXES/d' "$here/../mutex-vm/guest.config" > "$out/fragment"
    case $arm in
        mutex|rwsem|rwlock|group) echo CONFIG_PROJ63_MUTEX_PI=y >> "$out/fragment" ;;
    esac
    case $arm in
        rwsem|rwlock|group) echo CONFIG_PROJ63_RWSEM_PI=y >> "$out/fragment" ;;
    esac
    case $arm in
        rwlock) echo CONFIG_PROJ63_RWLOCK_PI=y >> "$out/fragment" ;;
        group) echo CONFIG_PROJ63_READER_GROUP_PI=y >> "$out/fragment" ;;
    esac
    km=(make --no-print-directory -C "$src" O="$out" ARCH=x86_64)
    "${km[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig
    "${km[@]}" -j"${JOBS:-16}" bzImage
    printf '%s\n' "$source_id" > "$out/proj63-source"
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
done
