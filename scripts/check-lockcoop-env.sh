#!/usr/bin/env bash
# Read-only diagnostics for building and loading LockCoop on the running kernel.
set -u
release=$(uname -r)
tree=${KERNEL_SRC:-/lib/modules/$release/build}
failed=0
block() { printf 'BLOCK  %s\n' "$*"; failed=1; }
printf 'Kernel %s\n' "$release"
if [[ -r /proc/config.gz ]]; then
  config=$(gzip -dc /proc/config.gz) || exit 1
elif [[ -r /boot/config-$release ]]; then
  config=$(cat "/boot/config-$release") || exit 1
else
  config=''
  echo 'UNKNOWN  running kernel config unavailable'
fi
for key in SCHED_CLASS_EXT BPF_SYSCALL KPROBES DEBUG_INFO_BTF; do
  if [[ -n $config ]]; then
    if grep -qx "CONFIG_$key=y" <<< "$config"; then echo "OK  CONFIG_$key=y"
    else block "CONFIG_$key is disabled or absent"; fi
  fi
done
[[ -r /sys/kernel/btf/vmlinux ]] || block 'running kernel BTF unreadable'
[[ -r /sys/kernel/sched_ext/state ]] || block 'sched_ext state unavailable'
if [[ -r /sys/kernel/sched_ext/state ]]; then cat /sys/kernel/sched_ext/state; fi
if [[ -r /sys/kernel/tracing/available_filter_functions ]]; then
  echo 'OK  tracefs function list readable'
else
  echo 'UNKNOWN  tracefs function list unreadable; check tracefs mount and probe permissions'
fi
awk '/^CapEff:/ {print "Effective capability mask", $2}' /proc/self/status
if [[ -r /proc/sys/kernel/unprivileged_bpf_disabled ]]; then
  printf 'unprivileged_bpf_disabled='
  cat /proc/sys/kernel/unprivileged_bpf_disabled
fi
if [[ -f $tree/tools/sched_ext/Makefile && -d $tree/tools/lib/bpf ]]; then
  printf 'Source candidate %s; compare make -s kernelrelease with uname -r\n' "$tree"
else
  block "missing sched_ext/libbpf source in $tree (build prerequisite)"
fi
exit "$failed"
