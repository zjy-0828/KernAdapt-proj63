#!/usr/bin/env bash
# Compile locking/diagnostic objects under configurations the two QEMU guests do not cover.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
archive=$(realpath "${1:?usage: compat.sh LINUX_6.18_ARCHIVE NEW_DIRECTORY}")
out=$(realpath -m "${2:?supply a new directory}")
[[ $# == 2 && ! -e $out ]] || { echo 'use a fresh directory' >&2; exit 2; }
printf '%s  %s\n' 9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b "$archive" | sha256sum -c
mkdir -p "$out/source"
tar -xf "$archive" -C "$out/source" --strip-components=1
for lock in mutex rwsem; do
    patch -d "$out/source" -p1 --fuzz=0 < "$here/../../../kernel/patches/proj63/ordinary-$lock-pi.patch"
done
for mode in nodebug hung debug combined rt; do
    build=$out/$mode
    mkdir "$build"
    cfg=(64BIT EXPERT PROC_FS)
    opts=(kernel/locking/rwsem.o kernel/locking/percpu-rwsem.o)
    case $mode in
        nodebug) cfg+=(PROJ63_RWSEM_PI) ;;
        hung) cfg+=(PROJ63_RWSEM_PI DEBUG_KERNEL DETECT_HUNG_TASK DETECT_HUNG_TASK_BLOCKER); opts+=(kernel/hung_task.o) ;;
        debug) cfg+=(PROJ63_RWSEM_PI DEBUG_KERNEL DEBUG_RWSEMS) ;;
        combined) cfg+=(SMP PROJ63_RWSEM_PI PROJ63_MUTEX_PI DEBUG_KERNEL PROVE_LOCKING DETECT_HUNG_TASK DETECT_HUNG_TASK_BLOCKER); opts+=(kernel/hung_task.o kernel/locking/rtmutex_api.o kernel/locking/ww_rt_mutex.o) ;;
        rt) cfg+=(SMP PREEMPT_RT) ;;
    esac
    printf 'CONFIG_%s=y\n' "${cfg[@]}" > "$build/fragment"
    km=(make --no-print-directory -s -C "$out/source" O="$build" ARCH=x86_64)
    "${km[@]}" KCONFIG_ALLCONFIG="$build/fragment" allnoconfig
    for sym in "${cfg[@]}"; do grep -qx "CONFIG_$sym=y" "$build/.config" || { echo "missing $mode $sym"; exit 1; }; done
    if [[ $mode == hung ]] && grep -qx CONFIG_DEBUG_RWSEMS=y "$build/.config"; then exit 1; fi
    if [[ $mode == debug || $mode == nodebug ]] && grep -qx CONFIG_DETECT_HUNG_TASK_BLOCKER=y "$build/.config"; then exit 1; fi
    "${km[@]}" -j"${JOBS:-8}" "${opts[@]}"
    (cd "$build" && sha256sum .config "${opts[@]}")
    echo "PASS $mode"
done
