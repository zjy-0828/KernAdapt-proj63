#!/bin/bash
# SPDX-License-Identifier: MIT
# AI-assisted. Select original in-tree fixture entry points only in test images.
set -euo pipefail
: "${S:?}" "${KA_LAB:?}" "${T:?}"
flock -xn 9
out=$S/$1
mkdir "$out"
cd "$S/repo"
for arm in off:00000 on:11111 A:11100 B:11110; do
  name=${arm%:*}
  bits=${arm#*:}
  [[ ! -e "$out/$name" ]]
  KA_RUN="$out/$name" KA_LEGACY=$name bash "$T/stage.sh" "$bits" 11
  gen=$out/$name/obj/usr/gen_init_cpio
  for mode in old v5; do
    if [[ $mode == old ]]; then target=proj63_rwlock_fixture; else target=proj63_typed_reader_fixture; fi
    cat > "$out/$name/$mode-init" <<EOF
#!/bin/busybox sh
set -eu
bb=/bin/busybox
\$bb mount -t proc proc /proc
\$bb mount -t sysfs sysfs /sys
echo -1 > /proc/sys/kernel/sched_rt_runtime_us
\$bb taskset -p 1 1
echo "P63_GUEST release=\$(\$bb uname -r) online=\$(\$bb cat /sys/devices/system/cpu/online) rt_runtime_us=\$(\$bb cat /proc/sys/kernel/sched_rt_runtime_us) rt_period_us=\$(\$bb cat /proc/sys/kernel/sched_rt_period_us)"
echo P63RUN_TRIGGER_BEGIN
echo 1 > /sys/module/$target/parameters/run
echo P63RUN_TRIGGER_END
echo KA_GUEST_DONE
exec /bin/busybox sleep 15
EOF
    cat > "$out/$name/$mode-list" <<EOF
dir /dev 755 0 0
dir /sys 755 0 0
dir /proc 755 0 0
dir /bin 755 0 0
nod /dev/console 600 0 0 c 5 1
file /bin/busybox /usr/bin/busybox 755 0 0
file /init $out/$name/$mode-init 755 0 0
EOF
    "$gen" "$out/$name/$mode-list" > "$out/$name/$mode.cpio"
  done
  (cd "$out/$name"; sha256sum *.cpio *-init *-list > ramdisks.sha256)
done
