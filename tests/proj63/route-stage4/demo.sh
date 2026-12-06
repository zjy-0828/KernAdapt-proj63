#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../../.." && pwd)
ev="$root/evidence/proj63/2026-12-07-route-stage4";kind=${1:-show}
(cd "$ev" && sha256sum --quiet -c SHA256SUMS)
if [[ "$kind" == show ]];then
 python3 - "$ev/summary.json" <<'PY'
import json,sys
for row in json.load(open(sys.argv[1])):
 if row['mode']!='trace':continue
 print(row['arm'],row['typed_timeline'][0],row['ordinary'])
 print('Hard IRQ and BH',row['irq'])
PY
 exit
fi
out=${2:-$(mktemp -d -t kernadapt-thread-rwlock-XXXXXXXX)};mkdir -p "$out";out=$(realpath "$out");test ! -e "$out/inputs"
tar -xf "$ev/inputs.tar.gz" -C "$out"
(cd "$out/inputs" && sha256sum --quiet -c "$ev/build-inputs.sha256")
python3 "$here/verify-inputs.py" "$out/inputs" "$ev/freeze.json"
if [[ "$kind" == verify ]];then
 tar -xf "$ev/boots.tar.gz" -C "$out"
 python3 "$here/matrix.py" replay "$out/functional"
 cmp "$out/functional/summary.json" "$ev/summary.json"
elif [[ "$kind" == live ]];then
 arm=${3:-on};[[ "$arm" == on || "$arm" == off ]]
 python3 "$here/boot.py" --qemu-tools "$root/tests/proj63/mutex-vm" --qemu-lab "${QEMU_LAB:-$HOME/proj63-vm-stage1}" --kernel "$out/inputs/$arm/bzImage" --initrd "$out/inputs/functional.cpio" --mode trace --id "live-$(date +%s%N)" --suite functional --out "$out/boot"
 PYTHONPATH="$here" python3 - "$arm" "$out/boot/serial.txt" <<'PY'
import sys,pathlib
from audit import inspect
t=pathlib.Path(sys.argv[2]).read_text();r=inspect(t,sys.argv[1],'trace')
assert 'STAGE4_AFTER' in t and 'state=enabled ops=lockcoop' in next(v for v in t.splitlines() if 'STAGE4_AFTER' in v)
print(r['typed_timeline'][0],r['ordinary'],r['irq'],sys.argv[2])
PY
else exit 2;fi
