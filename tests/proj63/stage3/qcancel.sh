#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail
: "$S" "$T" "$J"
[[ /proc/$$/fd/9 -ef "$HOME/.cache/kernadapt-proj63/host-heavy.lock" ]]
flock -xn 9
dir=$J/$1
mkdir "$dir"
export KA_LAB=$dir/lab
KA_RUN="$dir/prepare" bash "$T/stage.sh" prepare
bash kernel/patches/stage3/first4.sh "$KA_LAB/linux"
l=$KA_LAB/linux
(cd "$l/kernel/locking"; cp "$KA_LAB/Makefile.F" Makefile; sha256sum rwsem.c rtmutex.c rwbase_rt.c > "$dir/inputs")
cp "$T/"{instrument.py,cancel.c} "$dir/"
patch --batch --fuzz=0 "$dir/cancel.c" < "$T/reserve-cancel-Q.patch"
(cd "$l";sha256sum kernel/locking/{rwsem.c,Makefile} > "$KA_LAB/lock-files.sha256")
python3 -IB "$dir/instrument.py" "$KA_LAB" baseline cancel
mkdir "$dir/obj"
cp "$J/joint/.config" "$dir/obj/.config"
make -C "$l" O="$dir/obj" olddefconfig
cmp "$dir/obj/.config" "$J/joint/.config"
make -C "$l" O="$dir/obj" -j16 bzImage
cd "$dir"
cp obj/arch/x86/boot/bzImage obj/.config obj/System.map "$l/kernel/locking/"{ka3_cancel.c,rwsem.c,rtmutex.c,Makefile} .
sha256sum bzImage .config System.map *.c Makefile > files.sha256
for m in reserve ordered race progress;do
 python3 -IB "$T/guest.py" "$dir/bzImage" "$S/busy.cpio" "$dir/$m" 4 "ka_cancel=$m" "KA_CANCEL END mode=$m" --timeout 160
 grep 'KA_CANCEL END' "$m/serial.log"
done
python3 -IB "$T/check_reserve.py" "$dir/reserve" > checked.json
