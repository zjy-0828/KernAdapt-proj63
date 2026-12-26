#!/usr/bin/env bash
# Add one boot-gated fixture to a pristine upstream tree, optionally with the reader PI stack.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../../.." && pwd -P)
archive=$(realpath "${1:?usage: ARCHIVE DESTINATION native|patched|optimized}")
dest=$(realpath -m "${2:?new destination}")
variant=${3:?native or patched}
[[ $# = 3 && ! -e $dest && ( $variant == native || $variant == patched || $variant == optimized ) ]]
echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c
mkdir -p "$dest"
tar -xf "$archive" -C "$dest" --strip-components=1
if [[ $variant != native ]]; then
  patches=(ordinary-rwsem-pi rwsem-reader-pi)
  if [[ $variant == optimized ]]; then patches+=(rwsem-reader-fast rwsem-writer-progress); fi
  for patchname in "${patches[@]}"; do
    patch -d "$dest" --fuzz=0 --batch -p1 < "$repo/kernel/patches/proj63/$patchname.patch"
  done
fi
install -m644 "$here/fixture.c" "$dest/kernel/locking/proj63_auto_readers.c"
echo 'obj-$(CONFIG_PROJ63_AUTO_READER_VM_TEST) += proj63_auto_readers.o' >> "$dest/kernel/locking/Makefile"
cat >> "$dest/kernel/Kconfig.locks" <<'CFG'

config PROJ63_AUTO_READER_VM_TEST
	bool "Disposable ordinary rwsem reader PI boot test"
	depends on SMP && PROVE_LOCKING && DETECT_HUNG_TASK_BLOCKER
	default n
	help
	  In a disposable guest, pass proj63.auto_readers=1 to exercise public
	  rwsem calls using CPUs 0 to 3. Leaves production boot unaffected.
CFG
