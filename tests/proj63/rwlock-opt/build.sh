#!/usr/bin/env bash
# Build stock fixtures with an optional second-stage patch. The old historical
# builders, patch inputs, fixed workloads, and debug checks remain reproducible.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
archive=$(realpath "${1:?usage: build.sh ARCHIVE FRESH_LAB perf|debug}")
lab=$(realpath -m "${2:?fresh output directory}")
kind=${3:?perf or debug}
[[ $# = 3 && ! -e $lab && ( $kind == perf || $kind == debug ) ]] || exit 2
tree=$lab/inputs
mkdir -p "$tree/tests/proj63" "$tree/kernel/patches/proj63"
cp -r "$here/../../../kernel/patches/proj63/." "$tree/kernel/patches/proj63/"
for suite in mutex-vm perf-vm rwlock-vm; do
    mkdir "$tree/tests/proj63/$suite"
    cp "$here/../$suite/"{build.sh,guest-init} "$tree/tests/proj63/$suite/"
done
cp "$here/../mutex-vm/guest.config" "$tree/tests/proj63/mutex-vm/"
for suite in perf-vm rwlock-vm; do
    cp "$here/../$suite/fixture.c" "$tree/tests/proj63/$suite/"
done
patches=$tree/kernel/patches/proj63
cat "$patches/rwlock-opt/writer-gate.patch" >> "$patches/thread-rwlock-pi.patch"
if [[ $kind == perf ]]; then
    builder=$tree/tests/proj63/perf-vm/build.sh
    # Only the two legacy arms needed in a 2x2 comparison need to be built.
    grep -Fxq 'for arm in base mutex rwsem rwlock group; do' "$builder"
    sed -i 's/^for arm in base mutex rwsem rwlock group; do$/for arm in rwsem rwlock; do/' "$builder"
else
    builder=$tree/tests/proj63/rwlock-vm/build.sh
fi
exec bash "$builder" "$archive" "$lab"
