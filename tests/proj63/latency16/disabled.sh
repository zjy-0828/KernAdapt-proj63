#!/bin/bash
# One compatibility boot of the exact release sources. No timing claims.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
label=${1:-release-off}
[[ $label =~ ^[a-z0-9-]+$ ]]
snap=$r/images/$label/Z
boot=$r/raw/$label
export CLOCK_LOCAL=1 SEPARATE_LINES=1 DIAG=0 EVENTS=0 SERVICE=0 LOCAL_CASE=0
export EXTRA_MEDIUM=0 AGED_ONCE=0 GRANT_TRACE=0 DISPATCH_TRACE=0 OWNER_TRACE=0 JOIN_TRACE=0
export CORE_ONLY=0 POLL_US=32 RELEASE_CHECK=0 ADMIT_WATCH=0
export SERIES=$(cut -c1-2 kernel/patches/latency16/series|paste -sd,)
exec 8>>"$r/series.lock"
flock 8
test ! -e "$snap" && test ! -e "$r/Z.$label.log" && test ! -e "$boot" || {
 echo "Choose a fresh name to preserve $label" >&2
 exit 2
}
"$t/build.sh" Z >"$r/Z.$label.log" 2>&1 || { tail -12 "$r/Z.$label.log"; exit 1; }
"$t/freeze.sh" Z "$label"
cmp "$snap/candidate.json" evidence/proj63/2026-12-16-latency/checks/selected-core.json
python3 -B "$t/boot.py" "$snap/bzImage" "$boot" \
 'p63.n=64 p63.u=10000 p63.warm=8 p63.mask=0xfffffff p63.short=320000 p63.long=1600000 p63.med=4000000' --timeout 180
python3 -B "$t/general_check.py" "$boot" >"$boot/checked.json"
python3 -B "$t/disabled.py" "$label" --dump
