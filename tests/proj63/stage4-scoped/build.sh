#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Sole build owner invokes after source/test freeze.
set -euo pipefail
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
j=$(dirname "$(realpath "$0")"); root=$(realpath "$j/../../..")
run=$(realpath "${1:?prepared run directory}"); r="$run/receipt"; s="$run/linux"; o="$run/obj"
[[ -s "$r/prepared" && ! -e "$r/build-start" ]]
arm=$(cat "$r/arm"); profile=$(cat "$r/profile"); fixture=$(cat "$r/fixture")
[[ $arm != invalid ]]
lock="$HOME/.cache/kernadapt-proj63/host-heavy.lock"
mkdir -p "$(dirname "$lock")"
if ! [[ -e /proc/$$/fd/9 && /proc/$$/fd/9 -ef "$lock" ]]; then exec 9>"$lock"; fi
flock -xn 9 || { echo "Host heavy-work lock busy" >&2; exit 1; }
(cd "$root"; sha256sum -c "$r/repo-inputs.sha256")
(cd "$s"; sha256sum -c "$r/source.sha256")
cmp "$o/.config" "$r/final.config"
python3 -B "$j/configcheck.py" "$o/.config" "$arm" "$profile"
date -Is > "$r/build-start"
# Temporary test-only observation in the isolated generated tree; always restore.
core="$s/kernel/sched/core.c"
restore_core() {
 if [[ -f "$r/core-original.c" ]]; then cp "$r/core-original.c" "$core"; cmp "$r/core-original.c" "$core"; fi
}
if [[ $fixture == bridge || $fixture == storm ]]; then
 cp "$core" "$r/core-original.c"
 trap restore_core EXIT
 python3 -B - "$core" "$r/core-observed.c" <<'PY'
from pathlib import Path
import sys
p,q=map(Path,sys.argv[1:])
old=p.read_bytes(); marker=b"\tp->prio = prio;"
assert old.count(marker)==1
new=old.replace(marker,marker+b"\n\t{\n\t\textern void r3_writeback(struct task_struct *, int);\n\t\tr3_writeback(p, prio);\n\t}")
p.write_bytes(new); q.write_bytes(new)
PY
 sha256sum "$r/core-original.c" "$r/core-observed.c" > "$r/observer.sha256"
fi
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=scoped-review KBUILD_BUILD_VERSION=1
export KBUILD_BUILD_TIMESTAMP='2026-12-25 00:00:00 +0000'
printf '%s\n' "JOBS=${JOBS:-12}" "KCFLAGS=${KCFLAGS:-}" "W=1" "KBUILD_BUILD_USER=$KBUILD_BUILD_USER" "KBUILD_BUILD_HOST=$KBUILD_BUILD_HOST" "KBUILD_BUILD_TIMESTAMP=$KBUILD_BUILD_TIMESTAMP" > "$r/build-env.txt"
(cd "$s"; make O="$o" -j"${JOBS:-12}" W=1 bzImage) 2>&1 | tee "$r/build.log"
restore_core
cmp "$o/.config" "$r/final.config"
python3 -B "$j/configcheck.py" "$o/.config" "$arm" "$profile"
test -s "$o/arch/x86/boot/bzImage"
cp "$o/arch/x86/boot/bzImage" "$run/bzImage"; cp "$o/System.map" "$r/System.map"
bash "$s/scripts/extract-ikconfig" "$run/bzImage" > "$r/embedded.config"
cmp "$r/embedded.config" "$r/final.config"
check_object() {
 if [[ $2 == yes ]]; then test -s "$o/kernel/locking/$1.o"; else test ! -e "$o/kernel/locking/$1.o"; fi
}
source_pi=no; group=no; spin=no
case "$arm" in group) group=yes; source_pi=yes;; spin) spin=yes; source_pi=yes;; both) group=yes; spin=yes; source_pi=yes;; esac
check_object proj63_pi_source "$source_pi"
check_object proj63_group "$group"
check_object proj63_spin_pi "$spin"
if [[ $fixture == none ]]; then test ! -e "$o/kernel/review.o"; test ! -e "$s/kernel/review.c"; fi
(cd "$run"
 sha256sum bzImage receipt/final.config receipt/embedded.config receipt/System.map
 find obj/kernel/locking -maxdepth 1 -name '*.o' -type f -print0 | sort -z | xargs -0 sha256sum
 for f in obj/kernel/fork.o obj/kernel/sched/*.o; do test ! -f "$f" || sha256sum "$f"; done
 if [[ $fixture != none ]]; then sha256sum linux/kernel/review.c obj/kernel/review.o receipt/fixture.c; fi
 if [[ $fixture == bridge || $fixture == storm ]]; then sha256sum receipt/core-original.c receipt/core-observed.c; fi
) > "$r/build.sha256"
(cd "$root"; sha256sum -c "$r/repo-inputs.sha256")
(cd "$s"; sha256sum -c "$r/source.sha256")
date -Is > "$r/built"
