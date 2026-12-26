#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Creates one new disposable source+object tree; never starts a kernel build.
set -euo pipefail
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
j=$(dirname "$(realpath "$0")")
root=$(realpath "$j/../../..")
run=$(realpath -m "${1:?new run directory}")
arm=${2:?native|reference|off|q|invalid|group|spin|both}
profile=${3:?release|debug|kasan|kcsan}
fixture=${4:?none|off|group|scale|bridge|storm|reservation|spin|mixed|cost|handoff|pressure|latency}
seed=$(realpath "${5:-$j/q.config}")
archive=$(realpath "${LINUX_TAR:-$HOME/proj63-runtime/cache/linux-6.18.tar.xz}")
case "$arm" in native|reference|off|q|invalid|group|spin|both) ;; *) exit 2;; esac
case "$profile" in release|debug|kasan|kcsan) ;; *) exit 2;; esac
case "$fixture" in none) ;; off) [[ $arm == q || $arm == reference ]];;
 group|scale|bridge|storm|reservation) [[ $arm == group || $arm == both ]];;
 spin|handoff|cost) [[ $arm == spin || $arm == both ]];; mixed) [[ $arm == both ]];; pressure) [[ $arm == group || $arm == both ]];;
 latency) [[ $arm == native || $arm == reference || $arm == q || $arm == group ]];; *) exit 2;; esac
[[ $arm != invalid || $fixture == none ]]
case "$run/" in "$root/"*) echo "Run directory must be outside repository" >&2; exit 2;; esac
[[ ! -e $run ]]
mkdir -p "$(dirname "$run")"
mkdir "$run" "$run/linux" "$run/obj" "$run/receipt"
exec > >(tee "$run/receipt/prepare.log") 2>&1
r="$run/receipt"; s="$run/linux"; o="$run/obj"
q="$root/kernel/patches/stage3"; p="$root/kernel/patches/stage4-scoped"
git -C "$root" rev-parse HEAD > "$r/git-head"
if [[ -n ${FROZEN_SHA:-} ]]; then [[ $(cat "$r/git-head") == "$FROZEN_SHA" ]]; fi
git -C "$root" status --short > "$r/git-status"
git -C "$root" diff --no-ext-diff --binary HEAD > "$r/git-diff"
printf '%s\n' "$arm" > "$r/arm"; printf '%s\n' "$profile" > "$r/profile"
printf '%s\n' "$fixture" > "$r/fixture"
date -Is > "$r/prepare-start"
{ uname -a; gcc --version; ld --version; make --version; python3 --version; lscpu; } > "$r/toolchain-host.txt"
echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c -
sha256sum "$archive" > "$r/archive.sha256"
cp "$seed" "$r/seed.config"; sha256sum "$seed" > "$r/seed.sha256"
(cd "$root"; {
 printf '%s\n' tests/proj63/stage3/review/review.patch
 find kernel/patches/stage3 -maxdepth 1 -type f
 find tests/proj63/stage4-scoped -maxdepth 1 -type f
 printf "%s\n" tests/proj63/stage3/pressure.c tests/proj63/stage3/udf-init.c tests/proj63/latency16/bench.c
 if [[ $arm != native && $arm != reference ]]; then find kernel/patches/stage4-scoped -maxdepth 1 -type f; fi
} | sort -u | xargs -d '\n' sha256sum) > "$r/repo-inputs.sha256"
echo "94ad3a6630ccfeacbfa6f1a2b3cfb0b999ce5a4555b6915948c01fe15901fcd0  $root/tests/proj63/stage3/review/review.patch" | sha256sum -c -
cp "$q/review.sha256" "$q/first4.sha256" "$r/"
tar -xJf "$archive" -C "$s" --strip-components=1
if [[ $arm != native ]]; then
(cd "$s"
 patch -p1 --batch --fuzz=0 --forward --no-backup-if-mismatch < "$root/tests/proj63/stage3/review/review.patch"
 sha256sum -c "$q/review.sha256"
 bash "$q/first4.sh" "$PWD"
 sha256sum -c "$q/first4.sha256"
 grep -v '  kernel/locking/rwsem.c$' "$q/review.sha256" | sha256sum -c -
)
fi
if [[ $arm != reference && $arm != native ]]; then
 (cd "$p"; sha256sum -c series.sha256)
 cp "$p/series.sha256" "$r/"
 while read -r hash patchfile; do
   [[ $patchfile =~ ^[0-9]+-[a-z0-9-]+\.patch$ ]]
   (cd "$s"; patch -p1 --batch --fuzz=0 --forward --no-backup-if-mismatch < "$p/$patchfile")
 done < "$p/series.sha256"
fi
if [[ $fixture != none ]]; then
 if [[ $fixture == latency ]]; then
  python3 -B "$j/latency.py" > "$s/kernel/review.c"
 else
  python3 -B "$j/guest.py" "$fixture" > "$s/kernel/review.c"
 fi
 [[ -s "$s/kernel/review.c" ]]
 cp "$s/kernel/review.c" "$r/fixture.c"
 printf '\nobj-y += review.o\n' >> "$s/kernel/Makefile"
fi
(cd "$s"; {
 if [[ $arm == native ]]; then
  printf '%s\n' kernel/locking/rwsem.c kernel/locking/mutex.c kernel/locking/rtmutex.c kernel/sched/core.c kernel/sched/syscalls.c kernel/fork.c include/linux/sched.h init/Kconfig kernel/Kconfig.locks kernel/locking/Makefile
 else
  awk '{print $2}' "$q/review.sha256"
 fi
 if [[ $arm != reference && $arm != native ]]; then
  while read -r hash patchfile; do sed -n 's,^+++ b/,,p' "$p/$patchfile"; done < "$p/series.sha256"
 fi
 if [[ $fixture != none ]]; then printf '%s\n' kernel/review.c kernel/Makefile; fi
} | sort -u | xargs -d '\n' sha256sum) > "$r/source.sha256"
cp "$seed" "$o/.config"
cd "$s"
cfg() { scripts/config --file "$o/.config" "$@"; }
cfg -e SMP -e IRQ_WORK -e PREEMPT -d PREEMPT_RT -d SCHED_PROXY_EXEC -e FUTEX -e FUTEX_PI -e DEBUG_KERNEL -e BUG -e IKCONFIG
for flag in MUTEX_PI RWSEM_PI RWSEM_READER_PI RWLOCK_PI RWLOCK_READER_PI; do
 case "$arm" in reference|q|group|spin|both) cfg -e "PROJ63_$flag";; *) cfg -d "PROJ63_$flag";; esac
done
for flag in RWSEM_VM_TEST RWLOCK_VM_TEST RWLOCK_READER_VM_TEST LEGACY_VM_TESTS THREAD_RWLOCK_OBSERVE; do cfg -d "PROJ63_$flag"; done
if [[ $arm == off || $arm == invalid ]]; then cfg -d PROJ63_UDF_CRED_RWLOCK; fi
if [[ $arm == group || $arm == both || $arm == invalid ]]; then cfg -e PROJ63_GROUP_PI; else cfg -d PROJ63_GROUP_PI; fi
if [[ $arm == spin || $arm == both ]]; then cfg -e PROJ63_SPIN_PI; else cfg -d PROJ63_SPIN_PI; fi
cfg -d PROJ63_GROUP_UDF
cfg -d KASAN -d KCSAN
for flag in LOCKDEP PROVE_LOCKING LOCK_STAT DEBUG_LOCK_ALLOC DEBUG_ATOMIC_SLEEP DEBUG_RT_MUTEXES DEBUG_RWSEMS DEBUG_MUTEXES DEBUG_SPINLOCK DEBUG_PREEMPT; do
 if [[ $profile == release ]]; then cfg -d "$flag"; else cfg -e "$flag"; fi
done
case "$profile" in kasan) cfg -d SLUB_TINY -e KASAN -e KASAN_GENERIC -e KASAN_INLINE;; kcsan) cfg -e KCSAN;; esac
cp "$o/.config" "$r/requested.config"
make O="$o" olddefconfig
python3 -B "$j/configcheck.py" "$o/.config" "$arm" "$profile" | tee "$r/configcheck.log"
cp "$o/.config" "$r/final.config"
sha256sum "$r/requested.config" "$r/final.config" > "$r/config.sha256"
(cd "$root"; sha256sum -c "$r/repo-inputs.sha256")
(cd "$s"; sha256sum -c "$r/source.sha256")
date -Is > "$r/prepared"
