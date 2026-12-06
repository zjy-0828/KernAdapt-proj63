#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
ev="$repo/evidence/proj63/2026-12-07-route-rwlock"
case "${1:-show}" in
show) python3 "$here/show.py" "$ev/report";;
replay)
 (cd "$ev" && sha256sum --quiet -c SHA256SUMS)
 out=${2:-$(mktemp -d -t proj63-rwlock-replay-XXXXXXXX)}
 for name in pilot formal; do
  python3 "$here/archive.py" restore "$out/$name" "$ev" "$name"
  python3 "$here/bench.py" replay --out "$out/$name"
 done
 for n in by-arm.csv contrasts.csv paired-blocks.csv metrics.csv; do cmp "$out/formal/parsed/$n" "$ev/report/$n"; done
 python3 "$here/show.py" "$out/formal/parsed"
 ;;
*) echo "usage: $0 show | replay [fresh directory]" >&2; exit 2;;
esac
