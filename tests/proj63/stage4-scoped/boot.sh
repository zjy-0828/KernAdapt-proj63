#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Cold boot one verified image; preserve raw serial and exact receipts.
set -euo pipefail
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
j=$(dirname "$(realpath "$0")"); root=$(realpath "$j/../../..")
run=$(realpath "${1:?built run directory}"); out=$(realpath -m "${2:?new log directory}")
mode=${3:-}; r="$run/receipt"
[[ -s "$r/built" && ! -e "$out" ]]
fixture=$(cat "$r/fixture"); profile=$(cat "$r/profile")
case "$fixture" in none) [[ -z $mode ]];; off) [[ $mode == 1 ]];;
 group) [[ $mode == 1 || $mode == 8 || $mode == 9 || $mode == 14 ]];;
 spin|mixed) [[ $mode == 2 || $mode == 12 || $mode == 13 || ( $fixture == mixed && $mode =~ ^(1|7|8|9|14|15|16)$ ) ]];;
 cost|handoff|scale|bridge|storm|reservation) [[ -z $mode ]];; *) exit 2;; esac
mkdir -p "$(dirname "$out")"; mkdir "$out"
lock="$HOME/.cache/kernadapt-proj63/host-heavy.lock"
mkdir -p "$(dirname "$lock")"
if ! [[ -e /proc/$$/fd/9 && /proc/$$/fd/9 -ef "$lock" ]]; then exec 9>"$lock"; fi
flock -xn 9 || { echo "Host heavy-work lock busy" >&2; exit 1; }
(cd "$run"; sha256sum -c "$r/build.sha256") > "$out/image-verify.log"
(cd "$root"; sha256sum -c "$r/repo-inputs.sha256") > "$out/input-verify.log"
q=$(realpath "${QEMU_ROOT:-$HOME/proj63-runtime/qemu}")
export LD_LIBRARY_PATH="$q/usr/lib/x86_64-linux-gnu:$q/lib/x86_64-linux-gnu"
qemu="$q/usr/bin/qemu-system-x86_64"; bios="$q/usr/share/seabios/bios-256k.bin"
busybox=$(command -v busybox); file "$busybox" | grep -q 'statically linked'
printf '#!/bin/sh\necho GUEST_DONE\n/bin/busybox reboot -f\n' > "$out/init"
chmod +x "$out/init"
printf 'dir /dev 755 0 0\nnod /dev/console 600 0 0 c 5 1\ndir /bin 755 0 0\nfile /bin/busybox %s 755 0 0\nslink /bin/sh busybox 777 0 0\nfile /init %s 755 0 0\n' "$busybox" "$out/init" > "$out/cpio.list"
"$run/obj/usr/gen_init_cpio" "$out/cpio.list" > "$out/ram.cpio"
# Affinity is process-level; not evidence of physical/per-vCPU isolation.
: "${CPU_MASK:?set reviewed host CPU mask}"
: "${CPUS:=6}"; : "${BOOT_TIMEOUT:=180}"
if [[ $profile == kasan ]]; then : "${MEM_MB:=2048}"; else : "${MEM_MB:=1024}"; fi
params="console=ttyS0 panic=1 nokaslr loglevel=7 i8042.noaux"
[[ -z "$mode" ]] || params="$params stage4=$mode"
cmd=(taskset -c "$CPU_MASK" timeout "$BOOT_TIMEOUT" "$qemu" -L "$q/usr/share/qemu" -bios "$bios" -nodefaults -display none -serial stdio -no-reboot -accel kvm -cpu host -m "$MEM_MB" -smp "$CPUS" -initrd "$out/ram.cpio" -kernel "$run/bzImage" -append "$params")
printf '%q ' "${cmd[@]}" > "$out/command.txt"; printf '\n' >> "$out/command.txt"
{ date -Is; uname -a; cat /proc/sys/kernel/random/boot_id; "$qemu" --version; taskset -pc $$; printf 'run=%s fixture=%s mode=%s\n' "$run" "$fixture" "$mode"; lscpu; } > "$out/host.txt"
sha256sum "$run/bzImage" "$r/final.config" "$out/ram.cpio" "$qemu" "$bios" > "$out/boot-inputs.sha256"
set +e
"${cmd[@]}" </dev/null > "$out/serial.log" 2>&1
rc=$?
set -e
printf '%s\n' "$rc" > "$out/qemu-exit"
sha256sum "$out/serial.log" > "$out/serial.sha256"
date -Is > "$out/stopped"
[[ $rc -eq 0 ]]
[[ $(grep -c '^GUEST_DONE[[:space:]]*$' "$out/serial.log") == 1 ]]
grep -q 'reboot: Restarting system' "$out/serial.log"
if grep -E -i 'BUG:|WARNING:|Oops:|Kernel panic|possible circular locking|possible recursive locking|inconsistent lock state|scheduling while atomic|general protection fault|watchdog: BUG' "$out/serial.log"; then
 echo 'Kernel diagnostics: FAIL' >&2; exit 1
fi
if [[ $fixture != none ]]; then
 args=("$fixture" "$out/serial.log"); [[ -z "$mode" ]] || args+=(--mode "$mode")
 python3 -B "$j/verify.py" "${args[@]}" | tee "$out/verify.log"
fi
date -Is > "$out/accepted"
