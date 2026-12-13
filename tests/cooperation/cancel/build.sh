#!/usr/bin/env bash
set -eu
base=$(realpath "${1:?verified V5 source}")
cfg=$(realpath "${2:?validated C config}")
dest=$(realpath -m "${3:?new derived source}")
out=$(realpath -m "${4:?empty output}")
here=$(cd "$(dirname "$0")" && pwd)
test ! -e "$dest"
mkdir -p "$out"
test -z "$(ls -A "$out")"
cp -a --reflink=auto "$base" "$dest"
cp "$here/proj63_cancel_fixture.c" "$dest/kernel/locking/"
printf '\nobj-$(CONFIG_PROJ63_RWLOCK_READER_VM_TEST) += proj63_cancel_fixture.o\n' >> "$dest/kernel/locking/Makefile"
if [[ ${5:-original} == diagnostic ]]; then
  patch -d "$dest" -p1 --fuzz=0 < "$here/strict-diagnostic.patch"
fi
cp "$cfg" "$out/.config"
make -C "$dest" O="$out" olddefconfig
cmp "$cfg" "$out/.config"
make -C "$dest" O="$out" -j14 bzImage
