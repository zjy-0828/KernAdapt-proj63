#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Single Linux 6.18 x86-64 arm. Does not download inputs, boot a VM or measure performance.
set -euo pipefail
export PATH=/usr/bin:/bin LC_ALL=C LANG=C TZ=UTC0
repo=/opt/proj63; src=/mixed-source; out=/job/build-11; mix="$repo/tests/proj63/mixed-vm"
karch=/inputs/linux-6.18.tar.xz; busy=/b3in/busybox
die() { printf '%s\n' "$*" >&2; exit 1; }
hash() { printf '%s  %s\n' "$1" "$2" | sha256sum --check --strict --status || die "SHA256 mismatch or file missing: $2"; }
case "${1:-}" in
  replay) exec /bin/bash "$mix/replay-mixed11.sh" ;;
  prepare|build|check-tools) ;;
  *) die 'usage: prepare | build | check-tools | replay' ;;
esac
test "$(uname -m)" = x86_64 || die 'x86_64 required'
for t in gcc gcc-11 make bison flex bc pahole patch sha1sum ls echo mktemp gawk; do
  test -x "/usr/bin/$t" || die "missing external /usr/bin/$t"
done
test "$(readlink -f /usr/bin/gcc)" = /usr/bin/x86_64-linux-gnu-gcc-11 || die 'gcc name/target changed'
hash 821af3c74506283c179ca413bb33e6b528805a4dd8a5c09df125e5ad560a9e89 /usr/bin/gcc
if [[ $1 == check-tools ]]; then /usr/bin/gcc --version; exit 0; fi
hash 7ec8e69cd5aa636c16222c8e6f71a4300b29c8a34bdf0854bd1331edec218efc "$mix/build.sh"
hash d27f76e997432e9b7a57a24d2fd056064aae4df7cb724ba943128ae33fa50311 "$repo/patches/proj63/ordinary-mutex-pi.patch"
hash 3b8a5e1f1034f266e92446195384919a7e722e7e558a40f2318b2d92b358a92c "$repo/patches/proj63/ordinary-rwsem-pi.patch"
hash 6e8cef8352e4be84207d772f3eecd45d822bd8c13116cf36184e593954505cf6 "$mix/fixture.c"
hash e4f35ae1c7a12266c6178bf072661195fb837efb0f1df91effd6c84871c14530 "$repo/tests/proj63/mutex-vm/guest.config"
hash 2af3391682da63447f6c8807b71cbf6e2153a711777f562cb7c66a1ef188ee49 /b3in/guest-init
if [[ $1 == prepare ]]; then
  test -z "$(find "$src" -mindepth 1 -maxdepth 1 -print -quit)" || die 'source destination not empty'
  hash 9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b "$karch"
  tar -xf "$karch" -C "$src" --strip-components=1 --no-same-owner
  for n in ordinary-mutex-pi ordinary-rwsem-pi; do
    patch --batch --forward --fuzz=0 -p1 -d "$src" < "$repo/patches/proj63/$n.patch"
  done
  cat "$repo/docker/mixed11/Kconfig.append" >> "$src/kernel/Kconfig.locks"
  printf '%s\n' 'obj-$(CONFIG_PROJ63_MIXED_VM_TEST) += proj63_mixed_fixture.o' >> "$src/kernel/locking/Makefile"
  install -m644 "$mix/fixture.c" "$src/kernel/locking/proj63_mixed_fixture.c"
fi
hash 13cf3986894740885c3f1e73f18ec28803517457e6db1544dc200e706c25cb15 "$src/kernel/Kconfig.locks"
hash 0d28e2cb981eb0b0206d5ca4b451dde28419adb6024bf67b7acefa9c0f790bba "$src/kernel/locking/Makefile"
hash 6e8cef8352e4be84207d772f3eecd45d822bd8c13116cf36184e593954505cf6 "$src/kernel/locking/proj63_mixed_fixture.c"
if [[ $1 == prepare ]]; then printf 'Arm 11 inputs prepared; do not reuse this tree writable.\n'; exit 0; fi
# Refuse a writable source, even if this is a particular environment's default.
python3.10 -c 'import os,sys; sys.exit(0 if os.statvfs("/mixed-source").f_flag & os.ST_RDONLY else 2)'
hash b3c1009e1b5c927e537487c80639cdf404f69e3eb49371d9be5d841672be3ff9 "$busy"
if /usr/bin/readelf -l "$busy" | grep -F 'Requesting program interpreter'; then die 'static BusyBox required'; fi
cd /job
mkdir build-11  # fail on an existing O: do not inherit old objects
export HOME=/job/home TMPDIR=/tmp; mkdir -p "$HOME"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
sed '/CONFIG_PROJ63_MUTEX_VM_TEST/d' "$repo/tests/proj63/mutex-vm/guest.config" > "$out/fragment"
printf '%s\n' CONFIG_PROJ63_MIXED_VM_TEST=y CONFIG_DETECT_HUNG_TASK=y CONFIG_DETECT_HUNG_TASK_BLOCKER=y CONFIG_PROJ63_MUTEX_PI=y CONFIG_PROJ63_RWSEM_PI=y >> "$out/fragment"
hash 4c979d63920ee164d994df62c22c921b118054a5964d9d5b3b4b8360317fb9a8 "$out/fragment"
km=(/usr/bin/make --no-print-directory -C /mixed-source O=/job/build-11 ARCH=x86_64 CC=/usr/bin/gcc HOSTCC=/usr/bin/x86_64-linux-gnu-gcc-11 LD=/usr/bin/x86_64-linux-gnu-ld.bfd AS=/usr/bin/x86_64-linux-gnu-as AR=/usr/bin/x86_64-linux-gnu-ar NM=/usr/bin/x86_64-linux-gnu-nm OBJCOPY=/usr/bin/x86_64-linux-gnu-objcopy OBJDUMP=/usr/bin/x86_64-linux-gnu-objdump READELF=/usr/bin/x86_64-linux-gnu-readelf STRIP=/usr/bin/x86_64-linux-gnu-strip PAHOLE=/usr/bin/pahole PERL=/usr/bin/perl PYTHON3=/usr/bin/python3.10 YACC=/usr/bin/bison LEX=/usr/bin/flex)
"${km[@]}" KCONFIG_ALLCONFIG=/job/build-11/fragment allnoconfig
hash 8344c9fd44514a328aff8c9718afd465abf85aebdd71b1a435166670163734ec "$out/.config"
"${km[@]}" -j6 bzImage
hash 4121aa0cc1eb9b750536b0055bbc6408bad2960c4db3b71087d56a4f2323d96f "$out/arch/x86/boot/bzImage"
hash c0de73caaa9662c696f338614cdcd1387022bc528019fe39bc8446604583ad6f "$out/usr/gen_init_cpio"
hash d26b6f4c57fb14fe923e91f7980e56f3bdd7c0b1d6e09c6ccd9a098f04f8c293 "$repo/docker/mixed11/initramfs.list"
"$out/usr/gen_init_cpio" -t 0 "$repo/docker/mixed11/initramfs.list" > "$out/initramfs.cpio"
hash 7f396454bb7a6ec25efd0be02ad425b51e7f127d64f82c0298af51e790a665c6 "$out/initramfs.cpio"
printf 'Verified outputs (kernel and initramfs): %s\n' "$out"
