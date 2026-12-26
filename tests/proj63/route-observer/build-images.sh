#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../../.." && pwd -P)
archive=$(realpath "${1:?Linux 6.18 archive}")
lab=$(realpath -m "${2:?new lab directory}")
[[ $# == 2 && ! -e $lab ]]
mkdir -p "$lab"
src="$lab/source"
mkdir "$src" "$lab/patches"
echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c
tar -xf "$archive" -C "$src" --strip-components=1
for n in ordinary-mutex-pi ordinary-rwsem-pi rwsem-reader-pi rwsem-reader-fast rwsem-writer-progress; do
 cp "$repo/kernel/patches/proj63/$n.patch" "$lab/patches/"
 if [[ $n == ordinary-rwsem-pi ]]; then
    # Both foundational patches add a fixture/config at EOF. Keep the mutex
    # additions aside until the ordinary rwsem patch has seen the base EOF.
    for x in kernel/Kconfig.locks kernel/locking/Makefile; do
       tar -xOf "$archive" "linux-6.18/$x" > "$src/$x.base"
       diff --new-line-format='%L' --unchanged-line-format='' --old-line-format='' "$src/$x.base" "$src/$x" > "$src/$x.mutex_tail" || [[ $? == 1 ]]
       cp "$src/$x.base" "$src/$x"
    done
 fi
 patch --batch --fuzz=0 -d "$src" -p1 < "$lab/patches/$n.patch"
done
for x in kernel/Kconfig.locks kernel/locking/Makefile; do cat "$src/$x.mutex_tail" >> "$src/$x"; done
cp "$here/proj63_route_probe.c" "$lab/proj63_route_probe.c"
cp "$lab/proj63_route_probe.c" "$src/kernel/locking/proj63_route_probe.c"
echo 'obj-y += proj63_route_probe.o' >> "$src/kernel/locking/Makefile"
sed -e '/# CONFIG_SCHED_CLASS_EXT is not set/d' -e '/PROJ63_MUTEX_VM_TEST\|CONFIG_PROVE_LOCKING\|CONFIG_DEBUG_MUTEXES\|CONFIG_DEBUG_RT_MUTEXES/d' -e 's/CONFIG_NR_CPUS=2/CONFIG_NR_CPUS=4/' "$repo/tests/proj63/mutex-vm/guest.config" > "$lab/base.fragment"
cat >> "$lab/base.fragment" <<'CFG'
CONFIG_BPF=y
CONFIG_BPF_SYSCALL=y
CONFIG_BPF_JIT=y
CONFIG_BPF_JIT_ALWAYS_ON=y
CONFIG_DEBUG_INFO_DWARF4=y
CONFIG_DEBUG_INFO_BTF=y
CONFIG_SCHED_CLASS_EXT=y
CONFIG_FTRACE=y
CONFIG_FUNCTION_TRACER=y
CONFIG_DYNAMIC_FTRACE=y
CONFIG_DYNAMIC_FTRACE_WITH_DIRECT_CALLS=y
CONFIG_PERF_EVENTS=y
CONFIG_KPROBES=y
CONFIG_KPROBE_EVENTS=y
CONFIG_UPROBE_EVENTS=y
CONFIG_FTRACE_SYSCALLS=y
CONFIG_BPF_EVENTS=y
CONFIG_CGROUPS=y
CONFIG_CGROUP_BPF=y
CONFIG_CGROUP_SCHED=y
CONFIG_FAIR_GROUP_SCHED=y
CONFIG_NET=y
CONFIG_UNIX=y
CONFIG_INET=y
CONFIG_EPOLL=y
CONFIG_EVENTFD=y
CONFIG_SIGNALFD=y
CONFIG_TIMERFD=y
CONFIG_MEMFD_CREATE=y
CONFIG_TMPFS=y
CONFIG_SHMEM=y
CONFIG_DEBUG_FS=y
CONFIG_SCHED_DEBUG=y
CONFIG_SCHEDSTATS=y
CONFIG_SYSCTL=y
CONFIG_PROC_SYSCTL=y
CONFIG_PROC_FS=y
CONFIG_IKCONFIG=y
CONFIG_IKCONFIG_PROC=y
CONFIG_KALLSYMS_ALL=y
CFG
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=route-probe KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
for arm in native pi; do
 b="$lab/build-$arm";mkdir "$b";cp "$lab/base.fragment" "$b/fragment"
 if [[ $arm == pi ]]; then printf 'CONFIG_%s=y\n' PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWSEM_READER_PI >> "$b/fragment"; fi
 km=(make -s --no-print-directory -C "$src" O="$b" ARCH=x86_64)
 "${km[@]}" KCONFIG_ALLCONFIG="$b/fragment" allnoconfig > "$b/configure.log" 2>&1
 for s in BPF_JIT BPF_SYSCALL DEBUG_INFO_BTF SCHED_CLASS_EXT BPF_EVENTS KPROBE_EVENTS UPROBE_EVENTS SCHED_INFO FUTEX_PI; do grep -qx "CONFIG_$s=y" "$b/.config" || { echo "missing $arm $s";exit 1; }; done
 if [[ $arm == pi ]]; then for s in PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWSEM_READER_PI; do grep -qx "CONFIG_$s=y" "$b/.config"; done; fi
 "${km[@]}" -j"${JOBS:-8}" bzImage > "$b/compile.log" 2>&1 || { tail -60 "$b/compile.log";exit 1; }
 echo "BUILT $arm"
done
