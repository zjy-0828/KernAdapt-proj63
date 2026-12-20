#!/bin/bash
# SPDX-License-Identifier: MIT
# Called by the local coordinator with an exclusive host-heavy.lock on fd 9.
set -Eeuo pipefail
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
here=$(realpath "$(dirname "$0")")
S=$(realpath "$here/../..")
T=$S/repo/tests/proj63/stage3
R=$S/team4/smoke02/11111-11
B=$R/build
O=$S/cfg01-11111-11/obj
L=$S/candidate/linux
[[ -e /proc/$$/fd/9 && /proc/$$/fd/9 -ef "$HOME/.cache/kernadapt-proj63/host-heavy.lock" ]] &&
    flock -xn 9 || { echo 'Need exclusive host-heavy.lock on fd9' >&2; exit 75; }
[[ $# == 1 && $1 =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]*$ ]] || exit 64
out=$here/$1
mkdir "$out"
trap 'rc=$?; date -Is > "$out/end"; echo "$rc" > "$out/rc"; exit "$rc"' EXIT
date -Is > "$out/begin"
cat /proc/sys/kernel/random/boot_id > "$out/boot-id"
[[ $(cat "$R/obj.path") == "$O" && $(cat "$R/build.path") == "$B" ]]
[[ -e $R/passed && $O/source -ef $L ]]
verify_original() {
    (cd "$B"; sha256sum --quiet -c files.sha256)
    for name in .config Module.symvers System.map; do cmp "$O/$name" "$B/$name"; done
    cmp "$O/arch/x86/boot/bzImage" "$B/bzImage"
    (cd "$L"; sha256sum --quiet -c "$S/candidate/functional.sha256")
}
verify_original
(
    cd "$B"
    printf '%s  %s\n' \
       33f7f1802ee4cf2f397e62e6a1084a88807b91adc2f5354337570056aec0eaf3 bzImage \
       a63ec1a1c3ee07228ac5f80506a2a05267e40b3b563e580abf604f1ad229a4fb .config \
       f4b036a7c9fc88cab0b7b7c72ce7c670ed60efbac01d40f8a172c2d15149421b Module.symvers \
       457538108d568a7907c056c3df9d6f40270edb8b6bb883af8717794b8f933c25 System.map |
       sha256sum --quiet -c -
)
for key in PROJ63_RWSEM_READER_PI DEBUG_RWSEMS LOCKDEP PROVE_LOCKING DEBUG_LOCK_ALLOC \
    DETECT_HUNG_TASK_BLOCKER MODULES MODULE_UNLOAD SMP X86_64; do
    grep -qx "CONFIG_$key=y" "$B/.config"
done
for name in __proj63_init_rwsem_reader_bank __init_rwsem rt_mutex_base_init \
    lock_is_held_type debug_locks kthread_create_on_node kthread_stop_put \
    param_ops_int down_read up_read down_read_nested down_read_trylock \
    down_read_non_owner up_read_non_owner down_write up_write; do
    grep -Eq "[[:space:]]$name[[:space:]]vmlinux[[:space:]]" "$B/Module.symvers" ||
       { echo "missing module export $name" >&2; exit 2; }
done
mkdir "$out/module"
cp "$here"/{ka_contract.c,Makefile} "$out/module/"
cp "$here"/{init,verify.py,run.sh} "$out/"
cp "$B"/{files.sha256,checkout} "$out/"
sha256sum "$here"/{ka_contract.c,Makefile,init,run.sh,verify.py} "$T/guest.py" \
    "$T/../latency16/boot.py" "$O/usr/gen_init_cpio" /usr/bin/busybox > "$out/inputs.sha256"
# Only build the external module. Do not run olddefconfig, prepare or bzImage.
make -C "$L" O="$O" M="$out/module" -j2 modules > "$out/build.log" 2>&1 ||
    { cat "$out/build.log"; exit 1; }
if grep -Ei '\b(warning|error|fatal error):|undefined reference|modpost: .*undefined' "$out/build.log"; then
    exit 1
fi
ko=$out/module/ka_contract.ko
modinfo "$ko" > "$out/modinfo"
nm -u "$ko" > "$out/imports"
verify_original
for mode in 1 2; do
    d=$out/mode-$mode
    mkdir "$d"
    echo "$mode" > "$d/mode"
    cat > "$d/list" <<EOF
dir /bin 755 0 0
dir /dev 755 0 0
nod /dev/console 600 0 0 c 5 1
file /bin/busybox /usr/bin/busybox 755 0 0
slink /bin/sh busybox 777 0 0
file /init $out/init 755 0 0
file /mode $d/mode 644 0 0
file /ka_contract.ko $ko 644 0 0
EOF
    "$O/usr/gen_init_cpio" "$d/list" > "$d/root.cpio"
    python3 -IB "$T/guest.py" "$B/bzImage" "$d/root.cpio" "$d/guest" 4 \
        rdinit=/init "KA_CT END mode=$mode debug=1 empty=1,1" \
        "KA_CT UNLOAD debug=1 empty=1,1" KA_CT_INIT_OK --timeout 120 ||
        { tail -50 "$d/guest/serial.log"; exit 1; }
done
sha256sum --quiet -c "$out/inputs.sha256"
verify_original
python3 -IB "$out/verify.py" "$out" > "$out/checked.json"
(
    cd "$out"
    sha256sum begin boot-id checkout inputs.sha256 files.sha256 build.log modinfo imports \
        module/{Makefile,ka_contract.c,ka_contract.ko} init run.sh verify.py \
        mode-*/{list,mode,root.cpio} mode-*/guest/* checked.json > evidence.sha256
    sha256sum --quiet -c evidence.sha256
)
date -Is > "$out/passed"
cat "$out/checked.json"
