#!/bin/sh
# Run after booting the chosen target kernel. Save raw evidence for offline replay.
set -eu
export LC_ALL=C
if [ "$#" -ne 3 ]; then
    echo 'usage: capture.sh BUILD_DIR/manifest.tsv native|off|on NEW_OUTPUT' >&2
    exit 2
fi
manifest=$1
arm=$2
out=$3
case "$arm" in native|off|on) ;; *) exit 2 ;; esac
if ! test -r "$manifest"; then echo "cannot read $manifest" >&2; exit 1; fi
field() { awk -F '\t' -v arm="$arm" -v col="$1" '$1==arm {print $col}' "$manifest"; }
release=$(field 2)
arch=$(field 3)
if [ -z "$release" ] || [ "$(uname -r)" != "$release" ] || [ "$(uname -m)" != "$arch" ]; then
    echo "boot the $arm image ($release, $arch) first" >&2
    exit 1
fi
case " $(cat /proc/cmdline) " in
    *' proj63.auto_readers=1 '*) ;;
    *) echo 'boot with proj63.auto_readers=1' >&2; exit 1 ;;
esac
mkdir "$out"
printf '%s\n' "$arm" > "$out/arm"
uname -r > "$out/release"
uname -m > "$out/arch"
cat /proc/sys/kernel/random/boot_id > "$out/boot-id"
cat /sys/devices/system/cpu/online > "$out/online"
cat /sys/kernel/notes > "$out/kernel.notes"
gzip -dc /proc/config.gz > "$out/kernel.config"
hash=$(sha256sum "$out/kernel.config")
if [ "${hash%% *}" != "$(field 4)" ]; then echo 'booted configuration differs' >&2; exit 1; fi
# Keep only the experiment's command-line argument; other arguments can contain credentials.
echo proj63.auto_readers=1 > "$out/trigger"
dmesg -s 2097152 > "$out/kernel.log"
test -s "$out/kernel.log"
date -u '+%Y-%m-%dT%H:%M:%SZ' > "$out/finished-utc"
echo 'Captured; use target.py verify to validate the kernel identity and the fixture.'
