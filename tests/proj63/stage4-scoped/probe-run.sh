#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# The instrumentation belongs only in the disposable build. Separate receipts
# describe prepared sources and the final instrumented image.
set -euo pipefail
j=$(dirname "$(realpath "$0")")
base=$(realpath -m "$1")
kind=$2
mkdir -p "$HOME/.cache/kernadapt-proj63"
exec 9>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -xn 9
case "$kind" in
 exit) ram=$(realpath "$3"); bash "$j/prepare.sh" "$base" native kcsan none;;
 udf) bash "$j/prepare.sh" "$base" group debug none "$j/udf.config";;
 *) exit 2;;
esac
cd "$base/linux"
o=$base/obj
if [[ $kind == exit ]]; then
 cp "$j/exit-control.c" kernel/
 echo 'obj-y += exit-control.o' >>kernel/Makefile
 sha256sum kernel/exit-control.c kernel/Makefile >"$base/probe.sha256"
else
 scripts/config --file "$o/.config" -e PROJ63_GROUP_UDF -e PROJ63_UDF_CRED_RWLOCK -e UDF_FS
 make O="$o" olddefconfig
 grep -x CONFIG_PROJ63_GROUP_UDF=y "$o/.config"
 python3 -B "$j/udf-probe.py"
 sha256sum fs/udf/inode.c >"$base/probe.sha256"
fi
make O="$o" -j"${JOBS:-12}" bzImage
export IMAGE=$o/arch/x86/boot/bzImage
scripts/extract-ikconfig "$IMAGE" >"$base/embedded"
cmp "$base/embedded" "$o/.config"
sha256sum "$IMAGE" "$base/embedded" >>"$base/probe.sha256"
if [[ $kind == exit ]]; then
 q=${QEMU_ROOT:-$HOME/proj63-runtime/qemu}
 export LD_LIBRARY_PATH=$q/usr/lib/x86_64-linux-gnu:$q/lib/x86_64-linux-gnu
 timeout 120 "$q/usr/bin/qemu-system-x86_64" -L "$q/usr/share/qemu" \
   -bios "$q/usr/share/seabios/bios-256k.bin" -nodefaults -display none -serial stdio \
   -no-reboot -accel kvm -cpu host -m 1024 -smp 10 -initrd "$ram" -kernel "$IMAGE" \
   -append "console=ttyS0 panic=1 nokaslr loglevel=7 i8042.noaux" >"$base/serial.log" </dev/null
 grep 'EXIT_CONTROL 12800' "$base/serial.log"
 grep GUEST_DONE "$base/serial.log"
 grep ' D tasklist_lock$' "$o/System.map"
 if grep -E 'BUG:|WARNING:|Call Trace:|Kernel panic' "$base/serial.log"; then exit 1; fi
else
 export DISC=$base/fixture.udf
 bash "$j/fixture.sh" "$DISC"
 bash "$j/udf.sh" >"$base/ro.log"
 bash "$j/udf-rw.sh" >"$base/rw.log"
 grep 'KA_UDF_PASS id=r2 unmounts=2' "$base/ro.log"
 grep 'RW_PASS writers=2 chunks=512 verified=512 remount=16 unmount=2' "$base/rw.log"
 [[ $(grep -c 'UDF_PI lock=' "$base/ro.log") == 2 ]]
 [[ $(grep -c 'UDF_PI lock=.* effective=49 restored=120' "$base/ro.log") == 2 ]]
 [[ $(sed -n 's/.*UDF_PI lock=\([^ ]*\).*/\1/p' "$base/ro.log" | sort -u | wc -l) == 1 ]]
 if grep -E 'BUG:|WARNING:|Call Trace:|Kernel panic' "$base"/{ro,rw}.log; then exit 1; fi
fi
