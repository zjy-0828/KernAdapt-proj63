#!/bin/bash
# Emit the exact selected fixture for both the build and snapshot check.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
temp=$(mktemp -d)
trap 'rm -f "$temp/p63bench.c" "$temp/p63bench.c.rej" "$temp/p63bench.c.orig"; rmdir "$temp"' EXIT
cp "$t/bench.c" "$temp/p63bench.c"
apply_fixture_delta() {
 patch -s -d "$temp" -p1 --batch --forward --no-backup-if-mismatch --fuzz=0 < "$t/$1.patch" >&2
}
if [[ ${SEPARATE_LINES:-0} == 1 ]]; then
 apply_fixture_delta separate_lines
fi
case ${SERVICE:-0} in
 0) ;;
 1) apply_fixture_delta service ;;
 2) apply_fixture_delta service_both ;;
 3) apply_fixture_delta service_local ;;
 *) exit 2 ;;
esac
if [[ ${LOCAL_CASE:-0} == 1 ]]; then
 [[ ${SERVICE:-0} == 0 ]]
 apply_fixture_delta local
fi
if [[ ${EXTRA_MEDIUM:-0} == 1 ]]; then
 [[ ${LOCAL_CASE:-0} == 0 ]]
 apply_fixture_delta extra_medium
fi
if [[ ${AGED_ONCE:-0} == 1 ]]; then
 apply_fixture_delta aged_once
fi
if [[ ${GRANT_TRACE:-0} == 1 ]]; then
 apply_fixture_delta grant_stamp
fi
case ${CLOCK_LOCAL:-0} in
 0) ;;
 1) apply_fixture_delta clock_local ;;
 2) apply_fixture_delta clock_local; apply_fixture_delta clock_quarter ;;
 *) exit 2 ;;
esac
if [[ ${EVENTS:-0} == 1 ]]; then
 [[ ${SERVICE:-0} != 1 ]]
 apply_fixture_delta events
fi
if [[ ${OWNER_TRACE:-0} == 1 ]]; then
 [[ ${SERVICE:-0} == 0 && ${EXTRA_MEDIUM:-0} == 1 && ${EVENTS:-0} == 0 && ${JOIN_TRACE:-0} == 0 ]]
 PYTHONPATH="$t" python3 -B -c 'import sys, owner_trace as ot; sys.stdout.buffer.write(ot.bench(sys.stdin.buffer.read()))' <"$temp/p63bench.c"
elif [[ ${JOIN_TRACE:-0} == 1 ]]; then
 [[ ${SERVICE:-0} == 3 && ${DIAG:-0} == 0 && ${EVENTS:-0} == 0 && ${DISPATCH_TRACE:-0} == 0 ]]
 PYTHONPATH="$t" python3 -B -c 'import sys, join_probe as jp; sys.stdout.buffer.write(jp.bench(sys.stdin.buffer.read()))' <"$temp/p63bench.c"
elif [[ ${DISPATCH_TRACE:-0} == 1 ]]; then
 [[ ${SERVICE:-0} == 3 && ${DIAG:-0} == 0 && ${EVENTS:-0} == 0 ]]
 PYTHONPATH="$t" python3 -B -c 'import sys, dispatch_probe as dp; sys.stdout.buffer.write(dp.bench(sys.stdin.buffer.read()))' <"$temp/p63bench.c"
else
 cat "$temp/p63bench.c"
fi
