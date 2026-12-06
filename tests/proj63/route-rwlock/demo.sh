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
  if [[ "$name" = pilot ]]; then
   python3 "$here/bench.py" replay --out "$out/$name"
  else
   if python3 "$here/bench.py" replay --out "$out/$name" >"$out/expected-rejection.txt" 2>&1; then echo "expected telemetry rejection missing" >&2; exit 1; fi
   grep -q 'adapter telemetry loss/failure 06-1-on' "$out/expected-rejection.txt"
   python3 "$here/bench.py" replay --out "$out/$name" --telemetry retain
   python3 "$here/bench.py" replay --out "$out/$name" --telemetry clean-blocks --dest "$out/clean-pairs"
   cmp "$out/clean-pairs/contrasts.csv" "$ev/report/clean-contrasts.csv"
  fi
 done
 for n in by-arm.csv contrasts.csv paired-blocks.csv metrics.csv; do cmp "$out/formal/parsed/$n" "$ev/report/$n"; done
 python3 "$here/archive.py" restore "$out/ablation" "$ev" ablation
 python3 "$here/ablate.py" replay --out "$out/ablation"
 cmp "$out/ablation/parsed/paired.csv" "$ev/report/ablation-paired.csv"
 cmp "$out/ablation/parsed/solo.csv" "$ev/report/ablation-solo.csv"
 cp "$out/ablation/parsed/paired.csv" "$out/formal/parsed/ablation-paired.csv"
 cp "$out/clean-pairs/contrasts.csv" "$out/formal/parsed/clean-contrasts.csv"
 python3 "$here/report.py" "$out/formal/parsed" "$out/ablation/parsed" > "$out/recomputed-report.md"
 cmp "$out/recomputed-report.md" "$ev/REPORT.md"
 python3 "$here/show.py" "$out/formal/parsed" > "$out/recomputed-terminal.txt"
 cmp "$out/recomputed-terminal.txt" "$ev/terminal.txt"
 cat "$out/recomputed-terminal.txt"
 ;;
*) echo "usage: $0 show | replay [fresh directory]" >&2; exit 2;;
esac
