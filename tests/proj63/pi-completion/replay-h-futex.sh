#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
e="$p/../../../evidence/proj63/2026-12-09-h-futex"
(cd "$e" && sha256sum -c SHA256SUMS)
tmp=$(mktemp -d)
trap 'rm -r -- "$tmp"' EXIT
tar -xzf "$e/raw.tar.gz" -C "$tmp"
for run in formal early-run place-run; do
    python3 "$p/analyze-next.py" "$tmp/$run" "$tmp/new-$run"
    cmp "$tmp/new-$run/boots.csv" "$e/$run/boots.csv"
    cmp "$tmp/new-$run/decision.json" "$e/$run/decision.json"
done
for sample in base trial early place; do
    folder=diag-$sample
    if [ "$sample" = base ]; then folder=diag-run; fi
    python3 "$p/h-futex-trace.py" "$tmp/$folder" | diff -u "$e/$sample-trace.csv" -
done
tar -xzf "$e/spin/raw.tar.gz" -C "$tmp"
python3 "$p/h-futex-spin-results.py" "$tmp/spin-diagnostic" | diff -u "$e/spin/branches.csv" -
python3 - "$tmp" <<'PY'
import hashlib,json,re,sys
from pathlib import Path
tmp=Path(sys.argv[1])
for run in ('pair-run','place-pair-run','cancel-run','place-cancel-run','switch-run'):
    for serial in (tmp/run).glob('*.serial'):
        raw=serial.read_bytes()
        record=json.loads(serial.with_suffix('.json').read_text())
        assert record['boot'] and hashlib.sha256(raw).hexdigest()==record['sha']
        text=raw.decode(errors='replace')
        if run.endswith('pair-run'):
            rows=re.findall(r'PAIR stream=(\d+) worker=\d+ cookie=(\d+) cancelled=([01]) claimed=([01]) stale_rejected=1',text)
            assert len(set((r[0],r[1]) for r in rows))==256
            assert sum(r[2]=='1' for r in rows)==64 and all(r[3]=='0' for r in rows if r[2]=='1')
            assert 'PAIR_DONE' in text
        elif run.endswith('cancel-run'):
            assert 'CANCEL_PASS generation=10001 restored=20 unlocked=1 drained=1 next_generation=1' in text
        else:
            assert f'LEAN_FUTEX skip_absent_rwlock={int(serial.stem.endswith("T"))}' in text
PY
