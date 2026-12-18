#!/bin/bash
# SPDX-License-Identifier: MIT
# Guest only. The experiment is a separate Kbuild member outside kernel/locking.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
flavor=${1:-diag}
[[ $flavor =~ ^(off|diag|measure)$ ]] || exit 2
export KBUILD_BUILD_USER=p63 KBUILD_BUILD_HOST=cooperation KBUILD_BUILD_TIMESTAMP='Fri Dec 18 00:00:00 UTC 2026' KBUILD_BUILD_VERSION=1 LC_ALL=C
bash "$t/prepare.sh"
lab=${KA_LAB:-$PWD/results/coop}
s=$lab/linux
o=$lab/$flavor
mkdir -p "$o"
mkdir -p "$s/kernel/ka"
grep -qxF 'obj-y += ka/' "$s/kernel/Makefile" || echo 'obj-y += ka/' >> "$s/kernel/Makefile"
for f in "$t"/Kbuild "$t"/*.c "$t"/*.h "$t"/../latency16/{regress,guard,chain_check,assist_check}.c; do
  cmp -s "$f" "$s/kernel/ka/${f##*/}" || cp "$f" "$s/kernel/ka/"
done
sed -n '/^static enum hrtimer_restart never_arm(/,/^static int __init bench_init(/ { /^static int __init bench_init(/!p; }' "$t/../latency16/bench.c" > "$o/clock-probe"
grep -q 'static void clocks(int phase)' "$o/clock-probe"
cmp -s "$o/clock-probe" "$s/kernel/ka/latency_clocks.inc" || cp "$o/clock-probe" "$s/kernel/ka/latency_clocks.inc"
kmake() { make -C "$s" O="$o" KA_MODE="$flavor" -j"${JOBS:-16}" "$@"; }
if [[ ! -f $o/.config ]]; then
  kmake tinyconfig
  cat "$t/../latency16/config" "$t/scx.config" >>"$o/.config"
  for feature in MUTEX_PI RWSEM_PI RWSEM_READER_PI RWLOCK_PI RWLOCK_READER_PI; do
    if [[ $flavor != off ]]; then echo CONFIG_PROJ63_$feature=y; else echo "# CONFIG_PROJ63_$feature is not set"; fi
  done >>"$o/.config"
fi
kmake olddefconfig
for k in SCHED_CLASS_EXT BPF_EVENTS BPF_JIT DEBUG_INFO_BTF DYNAMIC_FTRACE FUNCTION_TRACER CGROUPS KVM_GUEST HIGH_RES_TIMERS TRACEPOINTS KALLSYMS_ALL SMP POSIX_TIMERS SYSFS TMPFS; do
  grep -qx "CONFIG_$k=y" "$o/.config" || { echo "missing $k"; exit 1; }
done
if grep -Eq '^CONFIG_(PREEMPT_RT|DEBUG_LOCK_ALLOC|PROJ63_.*(TEST|FIXTURE))=y' "$o/.config"; then exit 1; fi
test "$(grep -Ec '^CONFIG_PROJ63_.*_PI=y' "$o/.config" || true)" -eq "$([[ $flavor == off ]] && echo 0 || echo 5)"
kmake bzImage
sha256sum "$o/.config" "$o/arch/x86/boot/bzImage" "$o/vmlinux"
