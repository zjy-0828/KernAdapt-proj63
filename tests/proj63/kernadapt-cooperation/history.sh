#!/bin/bash
# SPDX-License-Identifier: MIT
# Read-only replay of original evidence. Run at the root of a complete Git checkout.
set -euo pipefail
cd "$(dirname "$0")/../../.."
export PYTHONDONTWRITEBYTECODE=1
orig=c69ae749f5a18ce993204f8be65c1d57e7a2da86
root=$(mktemp -d)
trap 'python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1])" "$root"' EXIT
git archive "$orig" -- tests | tar -xf - -C "$root"
python3 "$root/tests/verify_results.py"
for part in 07-pressure-final 07-kernel-nest-boundary 07-nest-placement 07-phase3-four-mode 07-phase4-kernel 07-phase4-search 08-nest-idle-prev; do
    e=evidence/proj63/2026-12-$part
    w=$root/$part
    mkdir "$w"
    echo "checking $part"
    (cd "$e" && sha256sum --quiet --strict -c SHA256SUMS)
    pack=raw
    if [[ $part = 07-phase4-search ]]; then pack=original-batch; fi
    tar xzf "$e/$pack.tar.gz" -C "$w"
    t=tests/proj63
    case "$part" in
        07-pressure-final)
            python3 "$t/route-stage1/audit.py" "$w/source-audited" "$w/replayed"
            python3 "$t/route-stage1/check-negative.py" "$w/source-audited" | diff - "$e/negative.txt";;
        07-kernel-nest-boundary)
            python3 "$t/nest-placement/kernel-audit.py" "$w/separate" | cmp - "$e/handoff.csv"
            python3 "$t/nest-placement/kernel-negative.py" "$w/separate/2-pi/serial.txt" | cmp - "$e/negative.txt";;
        07-nest-placement)
            python3 "$t/nest-placement/audit.py" "$w/formal" | cmp - "$e/placement.csv"
            python3 "$t/nest-placement/check-negative.py" "$w/formal/1-native/serial.txt" | cmp - "$e/negative.txt";;
        07-phase3-four-mode)
            python3 "$t/four-mode/analyze.py" "$w/f-matrix" "$w/verified"
            for f in by-arm paired; do cmp "$e/$f.csv" "$w/verified/$f.csv"; done
            python3 "$t/four-mode/check-cooperation.py" "$w/f-d2"
            python3 "$t/route-stage1/audit.py" "$w/ready" "$w/ready-verified"
            python3 "$t/route-stage1/check-negative.py" "$w/ready"
            python3 "$t/four-mode/check-cooperation.py" "$w/compat";;
        07-phase4-kernel)
            python3 "$t/kernel-four-mode/analyze.py" "$w/matrix" "$w/results"
            for f in waits summary cpu; do cmp "$e/$f.csv" "$w/results/$f.csv"; done;;
        07-phase4-search)
            python3 "$t/phase4-search/report.py" "$w" "$w/recomputed"
            python3 "$t/phase4-search/verify-sensitive.py" "$w/sensitivity"
            diff -rq "$w/recomputed" "$e/derived";;
        08-nest-idle-prev)
            python3 "$t/nest-idle-prev/audit.py" "$w/placement" | cmp - "$e/placement.csv"
            python3 "$t/nest-idle-prev/negative.py" "$w/placement/2-on/serial.txt" | cmp - "$e/negative.txt"
            python3 "$t/nest-idle-prev/windows.py" "$w" | cmp - "$e/windows.csv"
            for boot in full drain-D drain-E; do python3 "$t/nest-idle-prev/functional-audit.py" "$w/$boot"; done
            python3 "$t/nest-idle-prev/drain.py" "$w" | cmp - "$e/drain.csv";;
    esac
    echo "matched $part"
done
bash tests/proj63/pi-completion/replay-k.sh
echo 'matched 09-k-factorial'
bash tests/cooperation/replay.sh
echo 'matched cooperation including expected negatives'
python3 tests/proj63/latency16/review/from_git.py
echo 'matched 16-latency'
