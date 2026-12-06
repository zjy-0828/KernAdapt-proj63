#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
e="$here/../../../evidence/proj63/2026-12-07-route-db"
case "${1:-show}" in
 live)
  parent=$(mktemp -d "${TMPDIR:-/tmp}/proj63-db-demo.XXXXXX")
  echo "Live MariaDB guest and raw output: $parent/guest"
  exec "$0" boot "$parent/guest" "${DB_ARM:-both}";;
 show) exec python3 "$here/show.py" "$e/analysis";;
 verify)
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/proj63-db-verify.XXXXXX")
  python3 "$here/analyze.py" "$e/formal" "$tmp/analysis"
  diff -r "$e/analysis" "$tmp/analysis"
  python3 "$here/diag-audit.py" "$e/diagnostic" "$tmp/diag"
  diff -r "$e/diag-analysis" "$tmp/diag"
  (cd "$e" && sha256sum --quiet -c SHA256SUMS)
  echo "Verified committed inputs, timing, diagnostic traces and derived tables.";;
 boot)
  dest=${2:?pass a fresh output directory}
  [[ ! -e "$dest" ]]
  dest=$(realpath -m "$dest")
  mkdir -p "$dest"
  tar -xzf "$e/product-replay/images.tar.gz" -C "$dest"
  gunzip -c "$e/product-replay/formal.cpio.gz" > "$dest/formal.cpio"
  lab=${QEMU_LAB:-/home/zhoujingyi/proj63-vm-stage1}
  python3 "$here/run.py" "$dest/formal.cpio" "$dest/demo" --kernel-lab "$dest" --qemu-lab "$lab" --pilot "${3:-both}"
  python3 - "$here" "$dest/demo" <<'PYTHON'
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from analyze import boot
path,=Path(sys.argv[2]).glob("*/serial.txt")
r,_,_=boot(path.parent)
print(f"MariaDB OLTP arm={r['arm']} commits={r['commits']} TPS={r['tps']:.2f} "
      f"p99={r['p99_ms']:.2f}ms max={r['max_ms']:.2f}ms Jain={r['jain']:.6f} "
      f"retries={r['retries']}; serial={path}")
PYTHON
  ;;
 *) echo "usage: $0 show|verify|boot DIR [plain|coop|pi|both|legacy|sensor]" >&2; exit 2;;
esac
