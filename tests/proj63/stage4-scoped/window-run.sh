#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Screening only. Four logical CPU sets, two lock implementations on one kernel.
set -euo pipefail
j=$(dirname "$(realpath "$0")")
root=$(realpath "$j/../../..")
run=$(realpath "$1")
ram=$(realpath "$2")
out=$(realpath -m "$3")
[[ $(cat "$run/receipt/fixture") == pressure && $(cat "$run/receipt/profile") == release ]]
case "$out/" in "$root/"*) exit 2;; esac
exec 9>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -xn 9
(cd "$root"; sha256sum -c "$run/receipt/repo-inputs.sha256")
(cd "$run"; sha256sum -c receipt/build.sha256)
mkdir "$out"
cd "$out"
image=$run/bzImage
q=${QEMU_ROOT:-$HOME/proj63-runtime/qemu}
export LD_LIBRARY_PATH=$q/usr/lib/x86_64-linux-gnu:$q/lib/x86_64-linux-gnu
sha256sum "$ram" "$image" >image.txt
lane() {
 local lane=$1
 local mask="$((lane*6))-$((lane*6+5))"
 for b in 1 2 3; do
 for i in $((lane+1)) $((lane+5)) $((lane+9));do
  order='Q G'
  if (((b+i)%2)); then order='G Q';fi
  for arm in $order;do
   mode=3
   if ((i>8));then mode=2;fi
   if [[ $arm == G ]];then mode=$((mode+4));fi
   f=$b-$i-$arm.log
   taskset -c "$mask" timeout 120 "$q/usr/bin/qemu-system-x86_64" -L "$q/usr/share/qemu" -bios "$q/usr/share/seabios/bios-256k.bin" -nodefaults -display none -serial stdio -no-reboot -accel kvm -cpu host -m 1024 -smp 6 -initrd "$ram" -kernel "$image" -append "console=ttyS0 panic=1 nokaslr loglevel=7 i8042.noaux ka_pressure=$mode" </dev/null >"$f"
   grep -q GUEST_DONE "$f"
   grep -q 'KA_PRESSURE END' "$f"
   if grep -Eq 'BUG:|WARNING:|Call Trace:|Oops:|Kernel panic' "$f";then exit 1;fi
  done
 done
done
}
pids=()
for lane in 0 1 2 3;do lane "$lane" & pids+=($!);done
rc=0
for pid in "${pids[@]}";do wait "$pid" || rc=1;done
test "$rc" = 0
python3 -B "$j/windows.py" . >windows.csv
