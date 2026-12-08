#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../../.." && pwd)
ev="$repo/evidence/proj63/2026-12-07-route-stage3"
kind=${1:-show}
if [[ "$kind" == show ]]; then exec python3 "$here/show.py" "$ev/functional.json" "$ev/contrasts.csv"; fi
(cd "$ev" && sha256sum --quiet -c SHA256SUMS)
out=${2:-$(mktemp -d -t kernadapt-rwsem-XXXXXXXX)}
mkdir -p "$out"; out=$(realpath "$out"); [[ ! -e "$out/inputs" ]]
tar -xzf "$ev/inputs.tar.gz" -C "$out"
case "$kind" in
 live)
  arm=${3:-on}; [[ "$arm" == native || "$arm" == off || "$arm" == on ]]
  run_id=live-$(date +%s%N)
  python3 "$here/boot.py" --qemu-tools "$repo/tests/proj63/mutex-vm" --qemu-lab "${QEMU_LAB:-/home/zhoujingyi/proj63-vm-stage1}" --kernel "$out/inputs/$arm/bzImage" --initrd "$out/inputs/initrd" --mask "${PROJ63_DEMO_CPUS:-$(python3 -c 'import os; print(",".join(map(str, sorted(os.sched_getaffinity(0))[:6])))')}" --suite functional --mode trace --id "$run_id" --out "$out/boot"
  python3 - "$here" "$out/boot/serial.txt" "$arm" <<'EOF'
from pathlib import Path
import sys,json
sys.path.insert(0,sys.argv[1]);import audit
r=audit.inspect(Path(sys.argv[2]).read_text(),sys.argv[3],'trace')
print(json.dumps({'arm':r['arm'],'FIFO':r['fifo'][0], 'selected_reader':r['reader_donation_snapshots'][:1], 'actual_writer_slices':sum(x['actual'] for x in r['ordinary']), 'no_new_slices_after_all_cancel_ns':r['post_cancel_ns']},indent=2));print(sys.argv[2])
EOF
 ;;
 verify)
  tar -xzf "$ev/boots.tar.gz" -C "$out"
  for suite in functional latency; do ln -s "$out/inputs" "$out/$suite/inputs"; python3 "$here/batch.py" replay --out "$out/$suite"; done
  cmp "$out/functional/functional.json" "$ev/functional.json"
  cmp "$out/latency/parsed/contrasts.csv" "$ev/contrasts.csv"
 ;;
 *) echo 'usage: demo.sh show | verify [NEW_DIR] | live [NEW_DIR] [native|off|on]' >&2; exit 2;;
esac
