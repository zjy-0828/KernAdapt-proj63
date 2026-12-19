#!/bin/bash
# SPDX-License-Identifier: MIT
# AI-assisted, local x86 KVM testing only. Caller owns the host-heavy.lock lease.
# bash matrix.sh BATCH reuse | all | rest | PI-DH [...]
# reuse uses cfg02 and its unmodified original object directory. Fresh arms
# use an independent incremental O= directory in BATCH, unless KA_OBJ is set.
set -Eeuo pipefail
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
S=${S:-$HOME/ka-stage3-1220}
T=$S/repo/tests/proj63/stage3
export KA_LAB=$S/candidate
unset KA_UDF KA_UDF_DIAG
L=$KA_LAB/linux
cd "$S/repo"
[[ -e /proc/$$/fd/9 && /proc/$$/fd/9 -ef "$HOME/.cache/kernadapt-proj63/host-heavy.lock" ]] && flock -xn 9 || { echo 'need host-heavy.lock on fd9' >&2; exit 75; }
[[ $# -ge 2 && $1 =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]*$ ]] || exit 64
batch=$S/team4/$1
shift
mkdir "$batch"
date -Is > "$batch/begin"
trap 'rc=$?; date -Is > "$batch/end"; echo "$rc" > "$batch/rc"; exit "$rc"' EXIT
git rev-parse HEAD > "$batch/checkout"
git status --short > "$batch/worktree"
sha256sum "$0" "$T"/{stage.sh,guest.py,configtest.c,configcheck.py,debug.config,wwmodule/*} > "$batch/inputs.sha256"
case "$1" in
  reuse) arms=(reuse) ;;
  all|rest)
    mapfile -t arms < <(python3 "$T/configcheck.py" --matrix | tr ' ' '-')
    [[ ${#arms[@]} == 28 ]]
    [[ $1 != rest ]] || arms=("${arms[@]:1}")
    ;;
  *) arms=("$@") ;;
esac
for arm in "${arms[@]}"; do
  pi=${arm%-*}; dh=${arm#*-}
  if [[ $arm == reuse ]]; then pi=11111; dh=11; fi
  [[ $pi =~ ^[01]{5}$ && $dh =~ ^[01]{2}$ ]] || exit 64
  r=$batch/$pi-$dh
  mkdir "$r"
  echo "$(date -Is) start $arm"
  date -Is > "$r/begin"
  sha256sum --quiet -c "$batch/inputs.sha256"
  if [[ $arm == reuse ]]; then
    o=$S/cfg01-11111-11/obj
    b=$S/cfg02-11111-11
    [[ $(cat "$S/logs/cfgbuild02.rc") == 0 ]]
    cp "$S/logs/cfgbuild02.log" "$r/kernel.log"
  else
    o=${KA_OBJ:-$batch/obj}
    b=$r/build
    KA_OBJ="$o" KA_RUN="$b" bash "$T/stage.sh" "$pi" "$dh" configtest > "$r/kernel.log" 2>&1 || { tail -80 "$r/kernel.log"; exit 1; }
  fi
  printf '%s\n' "$b" > "$r/build.path"
  printf '%s\n' "$o" > "$r/obj.path"
  (cd "$b"; sha256sum --quiet -c files.sha256)
  (cd "$L"; sha256sum --quiet -c "$KA_LAB/functional.sha256")
  for name in .config Module.symvers System.map; do cmp "$o/$name" "$b/$name"; done
  cmp "$o/arch/x86/boot/bzImage" "$b/bzImage"
  cmp "$T/configtest.c" "$b/ka3_configtest.c"
  m=$r/module
  mkdir "$m"
  cp "$T/wwmodule/"{Makefile,ka_ww.c,init} "$m/"
  make -C "$L" O="$o" M="$m" -j2 modules > "$r/module.log" 2>&1 || { cat "$r/module.log"; exit 1; }
  modinfo "$m/ka_ww.ko" > "$r/modinfo"
  nm -u "$m/ka_ww.ko" > "$r/imports"
  cat > "$r/list" <<EOF
dir /bin 755 0 0
dir /dev 755 0 0
nod /dev/console 600 0 0 c 5 1
file /bin/busybox /usr/bin/busybox 755 0 0
slink /bin/sh busybox 777 0 0
file /init $m/init 755 0 0
file /ka_ww.ko $m/ka_ww.ko 644 0 0
EOF
  "$o/usr/gen_init_cpio" "$r/list" > "$r/ww.cpio"
  (cd "$r"; sha256sum build.path obj.path kernel.log module.log module/{ka_ww.c,Makefile,init,ka_ww.ko} ww.cpio modinfo imports > arm.sha256)
  opts=(--pi "$pi" --dh "$dh" --functional "$KA_LAB/functional.sha256" --build-log "$r/kernel.log" --build-log "$r/module.log" --mutations)
  modes=(1)
  if [[ $pi-$dh == 11111-11 ]]; then modes=(negative 1); fi
  for mode in "${modes[@]}"; do
    g=$r/guest-$mode
    rd=$r/ww.cpio
    extra=(--module "$m/ka_ww.ko")
    tags=("KA_CONFIG END mode=$mode" "KA_WW UNLOAD")
    if [[ $mode == negative ]]; then
      rd=$S/busy.cpio
      extra=(--negative)
      tags=("KA_CONFIG END mode=$mode" "KA_CONFIG REJECT scope=fixture")
    fi
    python3 "$T/guest.py" "$b/bzImage" "$rd" "$g" 4 "ka_config=$mode" "${tags[@]}" --timeout 180 || { tail -60 "$g/serial.log"; exit 1; }
    python3 "$T/configcheck.py" "$b" "$g" "${opts[@]}" "${extra[@]}" > "$r/checked-$mode.json"
  done
  sha256sum --quiet -c "$batch/inputs.sha256"
  (cd "$r"; sha256sum --quiet -c arm.sha256; sha256sum guest-*/* checked-*.json > results.sha256)
  date -Is > "$r/passed"
  echo "$(date -Is) PASS $pi-$dh"
done
