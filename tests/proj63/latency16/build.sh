#!/bin/bash
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
root=$PWD/results/dec16
a=$1
[[ $a =~ ^(P|N|O|B|C)$ ]] || exit 2
archive=${LINUX_TAR:-$HOME/proj63-runtime/cache/linux-6.18.tar.xz}
s=$root/$a
o=$root/obj-$a
export KBUILD_BUILD_USER=p63 KBUILD_BUILD_HOST=kvm KBUILD_BUILD_TIMESTAMP='Wed Dec 16 00:00:00 UTC 2026' KBUILD_BUILD_VERSION=1 LC_ALL=C
mkdir -p "$s" "$o"
if ! test -e "$s/Makefile"; then
 echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c -
 tar -xJf "$archive" -C "$s" --strip-components=1
fi
if [[ $a != N && ! -e $s/.p0 ]]; then
 while read -r h p; do
  f=kernel/patches/p0-1215/$p
  test -f "$f" || f=patches/proj63/$p
  echo "$h  $f" | sha256sum -c -
  patch -d "$s" -p1 --batch --fuzz=0 <"$f"
 done <kernel/patches/p0-1215/patches.sha256
 touch "$s/.p0"
fi
kmake() { make -C "$s" O="$o" -j"${JOBS:-20}" "$@"; }
if ! test -f "$o/.config"; then
 kmake tinyconfig
 cat "$t/config" >>"$o/.config"
 if [[ $a != N && $a != O ]]; then
  for feature in MUTEX_PI RWSEM_PI RWSEM_READER_PI RWLOCK_PI RWLOCK_READER_PI; do
   [[ $a == B && $feature == RWLOCK_READER_PI ]] || echo CONFIG_PROJ63_$feature=y >>"$o/.config"
  done
 fi
 kmake olddefconfig
fi
if [[ -f $t/bench.c && ${CORE_ONLY:-0} == 0 ]]; then
 cp "$t/bench.c" "$s/kernel/locking/p63bench.c"
 grep -q p63bench "$s/kernel/locking/Makefile" || echo 'obj-y += p63bench.o' >> "$s/kernel/locking/Makefile"
fi
kmake bzImage
sha256sum "$o/.config" "$o/arch/x86/boot/bzImage"
