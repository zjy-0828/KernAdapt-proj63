#!/usr/bin/env bash
# Replay into a fresh WSL directory. The hashes and original experiment stay intact.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../../.." && pwd -P)
lab=${KERNADAPT_QEMU_LAB:-"$HOME/proj63-vm-stage1"}
parent=${KERNADAPT_REVIEW_WORK:-"${TMPDIR:-/tmp}"}
mode=${1:-offline}
out=$(mktemp -d "$parent/kernadapt-route.XXXXXX")
echo "复验输出 $out"
export PYTHONDONTWRITEBYTECODE=1
case "$mode" in
  offline)
    python3 "$here/tools/analyze_route.py" "$here/factorial" "$out/analysis"
    python3 "$here/tools/analyze_sensor.py" "$here/sensor-pairs" "$out/sensor-analysis"
    diff -r "$here/analysis" "$out/analysis"
    diff -r "$here/sensor-analysis" "$out/sensor-analysis"
    ;;
  smoke|factorial|sensor)
    mkdir "$out/images"
    tar -xzf "$here/guest-images.tar.gz" -C "$out/images"
    python3 - "$here" "$out/images" <<'PY'
from hashlib import sha256
import json
from pathlib import Path
import sys
e, i = map(Path, sys.argv[1:])
m = json.loads((e / 'factorial/manifest.json').read_text())
s = json.loads((e / 'sensor-pairs/manifest.json').read_text())
checks = {'route-v2.cpio': m['initrd_sha'], 'route-sensor.cpio': s['initrd_sha']}
for dirname, arm in [('build-native','plain'),('build-pi','pi')]:
    checks[f'{dirname}/arch/x86/boot/bzImage'] = m['kernel_sha'][arm]
if s['kernel_sha'] != m['kernel_sha']['pi']:
    raise SystemExit('PI kernel hash mismatch')
for name, expected in checks.items():
    if sha256((i/name).read_bytes()).hexdigest() != expected:
        raise SystemExit(f'hash mismatch for {name}')
PY
    if [[ "$mode" == sensor ]]; then
      python3 "$here/tools/sensor_pairs.py" --repo "$repo" --qemu-lab "$lab" --kernel "$out/images/build-pi/arch/x86/boot/bzImage" --cpio "$out/images/route-sensor.cpio" --out "$out/sensor"
      python3 "$here/tools/analyze_sensor.py" "$out/sensor" "$out/sensor-analysis"
    else
      opts=()
      if [[ "$mode" == smoke ]]; then opts=(--pilot --arms both); fi
      python3 "$here/tools/run_route.py" --repo "$repo" --qemu-lab "$lab" --images "$out/images" --initrd "$out/images/route-v2.cpio" --out "$out/factorial" --profile futex "${opts[@]}"
      if [[ "$mode" == factorial ]]; then
        python3 "$here/tools/analyze_route.py" "$out/factorial" "$out/analysis"
      else
        python3 - "$out/factorial/01-both.json" "$out/factorial/01-both.serial.txt" <<'PY'
import json,re,sys
from pathlib import Path
meta=json.loads(Path(sys.argv[1]).read_text())
serial=Path(sys.argv[2]).read_text(errors='replace')
samples=re.findall(r'\bP63ROUTE trial=[^\n]+',serial)
good=(meta['exit']==0 and meta['attached'] and meta['complete'] and not meta['errors']
      and len(samples)==8 and all('class_before=2 waiting=19 class_wait=3 after=120 class_after=2' in x for x in samples)
      and 'P63ROUTE_DONE trials=8' in serial and 'ROUTE_CONVOY_END' in serial)
if not good: raise SystemExit('smoke evidence incomplete')
print('Verified eight real EXT/RT/EXT transitions and one completed original convoy.')
PY
      fi
    fi
    ;;
  *) echo "usage: bash $0 [offline|smoke|factorial|sensor]" >&2; exit 2 ;;
esac
