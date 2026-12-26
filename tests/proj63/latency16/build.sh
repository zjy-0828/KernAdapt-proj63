#!/bin/bash
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
root=$PWD/results/dec16
a=$1
[[ $a =~ ^(P|N|O|B|C|Z)$ ]] || exit 2
archive=${LINUX_TAR:-$HOME/proj63-runtime/cache/linux-6.18.tar.xz}
s=$root/$a
o=$root/obj-$a
if [[ ${EVENTS:-0} == 1 ]]; then o=$o-events; fi
export KBUILD_BUILD_USER=p63 KBUILD_BUILD_HOST=kvm KBUILD_BUILD_TIMESTAMP='Wed Dec 16 00:00:00 UTC 2026' KBUILD_BUILD_VERSION=1 LC_ALL=C
mkdir -p "$s" "$o"
if ! test -e "$s/Makefile"; then
 echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c -
 tar -xJf "$archive" -C "$s" --strip-components=1
fi
if [[ $a != N && ! -e $s/.p0 ]]; then
 while read -r h p; do
  f=kernel/patches/p0-1215/$p
  test -f "$f" || f=kernel/patches/proj63/$p
  echo "$h  $f" | sha256sum -c -
  patch -d "$s" -p1 --batch --fuzz=0 <"$f"
 done <kernel/patches/p0-1215/patches.sha256
 touch "$s/.p0"
fi
if [[ ${PREPARE_ONLY:-0} == 1 ]]; then
 [[ $a == P ]]
 python3 -B "$t/candidate.py" --check-only >/dev/null
 exit 0
fi
if [[ ${SERVICE:-0} != 0 && $a != C ]]; then
 echo 'An experimental service requires a C kernel' >&2
 exit 2
fi
if [[ $a == C || $a == Z ]]; then
 if [[ ! -e $root/P/.p0 ]]; then
  # Verify a pristine P0 source without compiling the P comparison arm.
  PREPARE_ONLY=1 "$t/build.sh" P
 fi
 if [[ -z "${SERIES:-}" ]]; then
  SERIES=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,)
 fi
 probe=()
 if [[ $a == Z ]]; then
  [[ ${DIAG:-0} == 0 && ${EVENTS:-0} == 0 && ${SERVICE:-0} == 0 ]]
  probe+=(--off)
 fi
 if [[ ${OWNER_TRACE:-0} == 1 ]]; then
  [[ ${CORE_ONLY:-0} != 1 && ${SERVICE:-0} == 0 && ${DIAG:-0} == 0 && ${EVENTS:-0} == 0 ]]
  probe+=(--owner-trace)
 fi
 if [[ ${JOIN_TRACE:-0} == 1 ]]; then
  [[ ${CORE_ONLY:-0} != 1 && ${SERVICE:-0} == 3 && ${DIAG:-0} == 0 && ${EVENTS:-0} == 0 ]]
  probe+=(--join-probe)
 fi
 if [[ ${DISPATCH_TRACE:-0} == 1 ]]; then
  [[ ${CORE_ONLY:-0} != 1 && ${SERVICE:-0} == 3 && ${GRANT_TRACE:-0} == 0 && ${DIAG:-0} == 0 ]]
  probe+=(--dispatch-probe)
 fi
 if [[ ${GRANT_TRACE:-0} == 1 ]]; then
  [[ ${CORE_ONLY:-0} != 1 && ${DIAG:-0} == 0 ]]
  probe+=(--grant-probe)
 fi
 if [[ ${DIAG:-0} == 1 && ,${SERIES:-}, == *,35,* ]]; then
  probe+=(--peer-probe)
 fi
 if [[ ${DIAG:-0} == 1 && ,${SERIES:-}, == *,36,* ]]; then
  probe+=(--wake-probe)
 fi
 if [[ ${DIAG:-0} == 1 && ,${SERIES:-}, == *,43,* ]]; then
  probe+=(--poll-probe)
 fi
 if [[ ${DIAG:-0} == 1 && ,${SERIES:-}, == *,4[12],* ]]; then
  probe+=(--count-probe)
 fi
 if [[ ${ADMIT_WATCH:-0} == 1 ]]; then
  [[ ${DIAG:-0} == 1 ]]
  probe+=(--watch)
 fi
 if [[ ${RELEASE_CHECK:-0} == 1 ]]; then
  [[ ${DIAG:-0} == 1 ]]
  probe+=(--release-probe)
 fi
 python3 "$t/candidate.py" "${probe[@]}" --set "$SERIES" --us "${POLL_US:-32}"
 case ${SERVICE:-0} in
  1) grep -q '^#define PROJ63_GUARD_ASSIST_AVAILABLE' "$s/include/linux/proj63_thread_rwlock_reader.h" ;;
  2) grep -q '^#define PROJ63_RWSEM_ASSIST_AVAILABLE' "$s/include/linux/rwsem.h" ;;
  3) grep -q '^#define PROJ63_GUARD_LOCAL_AVAILABLE' "$s/include/linux/proj63_thread_rwlock_reader.h" ;;
 esac
fi
if [[ ${EVENTS:-0} == 1 ]]; then
 cat "$s/Kconfig" "$t/diagnostic.kconfig" >"$s/Kconfig.p63events"
 export KBUILD_KCONFIG=Kconfig.p63events
fi
kmake() { make -C "$s" O="$o" -j"${JOBS:-20}" "$@"; }
if [[ ${EVENTS:-0} == 1 && -f "$o/.config" ]]; then kmake olddefconfig; fi
if ! test -f "$o/.config"; then
 kmake tinyconfig
 cat "$t/config" >>"$o/.config"
 if [[ $a != N && $a != O && $a != Z ]]; then
  for feature in MUTEX_PI RWSEM_PI RWSEM_READER_PI RWLOCK_PI RWLOCK_READER_PI; do
   [[ $a == B && $feature == RWLOCK_READER_PI ]] || echo CONFIG_PROJ63_$feature=y >>"$o/.config"
  done
 fi
 kmake olddefconfig
fi
sed -i '/^obj-y += p63gate_poll_check.o$/d; /^obj-y += p63reorder_check.o$/d; /^obj-y += p63late_check.o$/d; /^obj-y += p63count_check.o$/d; /^obj-y += p63spin_check.o$/d; /^obj-y += p63wake_check.o$/d; /^obj-y += p63peer_check.o$/d; /^obj-y += p63chain_check.o$/d; /^obj-y += p63release_check.o$/d; /^obj-y += p63admission.o$/d; /^obj-y += p63assist_check.o$/d; /^obj-y += p63mixed_check.o$/d' "$s/kernel/locking/Makefile"
if [[ ${DIAG:-0} == 1 ]]; then
 diag_sources=(fair regress guard)
 if [[ $a == C ]]; then
  diag_sources+=(chain_check)
  if [[ ,${SERIES:-}, == *,50,* ]]; then diag_sources+=(gate_poll_check); fi
  if [[ ,${SERIES:-}, == *,48,* ]]; then diag_sources+=(reorder_check); fi
  if [[ ,${SERIES:-}, == *,46,* ]]; then diag_sources+=(late_check); fi
  if [[ ,${SERIES:-}, == *,4[12],* ]]; then diag_sources+=(count_check); fi
  if [[ ,${SERIES:-}, == *,43,* ]]; then diag_sources+=(spin_check); fi
  if [[ ,${SERIES:-}, == *,35,* ]]; then diag_sources+=(peer_check); fi
  if [[ ,${SERIES:-}, == *,36,* ]]; then diag_sources+=(wake_check); fi
  if [[ ${RELEASE_CHECK:-0} == 1 ]]; then diag_sources+=(release_check); fi
  if grep -q 'priority_deadline' "$s/include/linux/rwsem.h"; then diag_sources+=(mixed_check); fi
  if grep -q 'writer_admission_ready' "$s/include/linux/rwsem.h"; then diag_sources+=(admission); fi
  if grep -q 'PROJ63_GUARD_ASSIST_AVAILABLE' "$s/include/linux/proj63_thread_rwlock_reader.h"; then diag_sources+=(assist_check); fi
 fi
 for src in "${diag_sources[@]}"; do
  [[ $src != fair && ( $a == N || $a == O || $a == B ) ]] && continue
  if [[ $a == C && $src == fair && ${ADMIT_WATCH:-0} == 1 ]]; then
   python3 -B "$t/admit_watch.py" >"$s/kernel/locking/p63fair.c"
  elif [[ $src == chain_check && ,${SERIES:-}, == *,58,* && ${RELEASE_CHECK:-0} == 1 ]]; then
   sed '1a#define P63_LATE_OWNER_CHECK 1' "$t/$src.c" >"$s/kernel/locking/p63$src.c"
  elif [[ $src == reorder_check && ,${SERIES:-}, == *,55,* ]]; then
   sed '1a#define P63_SELECT_CHECK 1' "$t/$src.c" >"$s/kernel/locking/p63$src.c"
  elif [[ $src == wake_check && ,${SERIES:-}, == *,5[34],* ]]; then
   {
    head -1 "$t/$src.c"
    if [[ ,$SERIES, == *,53,* ]]; then echo '#define P63_TAG_CHECK 1'; fi
    if [[ ,$SERIES, == *,54,* ]]; then echo '#define P63_PRECOUNT_CHECK 1'; fi
    tail -n +2 "$t/$src.c"
   } >"$s/kernel/locking/p63$src.c"
  elif [[ $src == assist_check && ,${SERIES:-}, =~ ,(59|60), && ${RELEASE_CHECK:-0} == 1 ]]; then
   sed "1a#define P63_NOTIFY_CHECK ${BASH_REMATCH[1]}" "$t/$src.c" >"$s/kernel/locking/p63$src.c"
  elif [[ $src == assist_check && ,${SERIES:-}, == *,52,* ]]; then
   sed '1a#define P63_EAGER_CHECK 1' "$t/$src.c" >"$s/kernel/locking/p63$src.c"
  elif [[ $src == late_check && ,${SERIES:-}, == *,51,* ]]; then
   sed '1a#define P63_LATE_DUAL 1' "$t/$src.c" >"$s/kernel/locking/p63$src.c"
  else
   cp "$t/$src.c" "$s/kernel/locking/p63$src.c"
  fi
  if ! grep -q "p63$src.o" "$s/kernel/locking/Makefile"; then
   sed -i '/^obj-y += p63bench.o$/d' "$s/kernel/locking/Makefile"
   echo "obj-y += p63$src.o" >>"$s/kernel/locking/Makefile"
  fi
 done
else
 sed -i '/^obj-y += p63fair.o$/d; /^obj-y += p63regress.o$/d; /^obj-y += p63guard.o$/d' "$s/kernel/locking/Makefile"
fi
if [[ ${CORE_ONLY:-0} == 1 ]]; then
 # A reused source directory might have been built with the bench before.
 [[ ${DIAG:-0} == 0 && ${EVENTS:-0} == 0 && ${SERVICE:-0} == 0 ]]
 sed -i '/^obj-y += p63bench.o$/d' "$s/kernel/locking/Makefile"
else
 "$t/fixture.sh" > "$s/kernel/locking/p63bench.c"
 if [[ ${EVENTS:-0} == 1 ]]; then
  cp "$t/events.h" "$s/kernel/locking/p63events.h"
  grep -qx 'CONFIG_TRACEPOINTS=y' "$o/.config"
 else
  ! grep -q 'p63ev_begin()' "$s/kernel/locking/p63bench.c" || exit 1
 fi
 grep -q p63bench "$s/kernel/locking/Makefile" || echo 'obj-y += p63bench.o' >> "$s/kernel/locking/Makefile"
fi
kmake bzImage
if [[ ${CORE_ONLY:-0} == 1 ]]; then
 ar t "$o/kernel/locking/built-in.a" >"$o/p63-core-members.txt"
 if grep -Eq '(^|/)(p63|proj63).*\.o$' "$o/p63-core-members.txt"; then
  echo 'Unexpected guest test object' >&2
  exit 1
 fi
fi
sha256sum "$o/.config" "$o/arch/x86/boot/bzImage"
