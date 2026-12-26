#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Verify a complete round trip only in a new, disposable Linux source tree.
set -euo pipefail
export LC_ALL=C
here=$(dirname "$(realpath "$0")")
root=$(realpath "$here/../../..")
out=$(realpath -m "${1:?new directory outside checkout}")
case "$out/" in "$root/"*) echo "Use a new directory outside checkout" >&2; exit 2;; esac
mode=${2:-enhanced}
case "$mode" in enhanced|with-upstream) ;; *) exit 2;; esac
archive=$(realpath "${LINUX_TAR:-$HOME/proj63-runtime/cache/linux-6.18.tar.xz}")
review=$root/tests/proj63/stage3/review/review.patch
q=$root/kernel/patches/stage3
rc=$root/kernel/patches/stage4-scoped
up=$root/kernel/patches/stage4-upstream
echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c -
echo "94ad3a6630ccfeacbfa6f1a2b3cfb0b999ce5a4555b6915948c01fe15901fcd0  $review" | sha256sum -c -
mkdir "$out"
mkdir "$out/linux"
cd "$out/linux"
tar -xJf "$archive" --strip-components=1
snapshot() { find . -type f -print0 | sort -z | xargs -0 sha256sum; }
snapshot > ../before.sha256
apply_patch() { patch --batch --fuzz=0 --no-backup-if-mismatch -p1 "$1" < "$2"; }
series() {
    local dir=$1 file=$2 direction=$3 hash name
    local -a order=(cat)
    [[ $direction != -R ]] || order=(tac)
    (cd "$dir"; sha256sum --strict -c "$file")
    "${order[@]}" "$dir/$file" | while read -r hash name; do
        apply_patch "$direction" "$dir/$name"
    done
}
apply_patch -N "$review"
sha256sum -c "$q/review.sha256"
bash "$q/first4.sh" "$PWD"
series "$rc" series.sha256 -N
snapshot > ../rc1.sha256
series "$here" series.sha256 -N
sha256sum --strict -c "$here/candidate.sha256"
if [[ $mode == with-upstream ]]; then
    series "$up" check.sha256 -N
    series "$up" check.sha256 -R
fi
series "$here" series.sha256 -R
snapshot > ../after-enhanced.sha256
cmp ../rc1.sha256 ../after-enhanced.sha256
echo 'PASS: RC1 restored'
series "$rc" series.sha256 -R
sha256sum -c "$q/first4.sha256"
grep -v '  kernel/locking/rwsem.c$' "$q/review.sha256" | sha256sum -c -
apply_patch -R "$q/first4.patch"
sha256sum -c "$q/review.sha256"
apply_patch -R "$review"
snapshot > ../after.sha256
cmp ../before.sha256 ../after.sha256
echo 'PASS: pristine Linux 6.18 restored (all regular files)'
