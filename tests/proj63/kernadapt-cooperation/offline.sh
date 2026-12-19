#!/bin/bash
# SPDX-License-Identifier: MIT
# Linux, Bash, Git, Python >=3.10 and core utilities. Never run guest binaries.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8 PYTHONUTF8=1
unset KA_LAB KA_CPUS KA_MAIN_CPU KA_REUSE
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
e=evidence/proj63/2026-12-18-kernadapt-cooperation
mode=${1:-all}
snapshot=()
case "$mode" in
  quick|all) ;;
  data)
    snapshot=(--snapshot)
    echo 'DATA ONLY: recompute current records without Git history. Use all for provenance.'
    ;;
  *) echo 'Choose quick, data or all' >&2; exit 2 ;;
esac
python3 -B -c 'import sys; sys.exit(sys.version_info < (3,10))'
scratch=$(mktemp -d)
finish() {
  local status=$?
  if [[ $status == 0 ]]; then
    python3 -B -c 'import shutil,sys; shutil.rmtree(sys.argv[1])' "$scratch"
  else
    echo "Verification stopped. Scratch files retained at $scratch" >&2
  fi
}
trap finish EXIT
verify() {
  local name=$1
  shift
  echo "[$(date -u +%T)] $name"
  python3 -B "$t/$name.py" "$@"
}
q="$scratch/qualified"
verify archive check
verify archive unpack "$e/qualification/boots.tar.xz" "$q"
verify custody "$q" "${snapshot[@]}"
verify binding "$q"
verify test_stats
verify test_host
for mod in critic profile_builder runtime_guard scx_executor_policy; do
  python3 -B "src/agent/tests/test_$mod.py"
done
python3 -B "$t/../latency16/review/from_git.py" | tee "$scratch/six.txt"
cmp "$scratch/six.txt" "$e/freeze/six-replay.txt"
verify witnesses "$q/qa3" "$scratch/witness"
diff -rq "$scratch/witness" "$e/witness"
verify illustrations --quick
python3 -B tests/regression/links.py
verify pilot "$q/pilotB" --replay
verify recount --pilot "$q/pilotB"
verify test_control "$q/pilotB" "$q/qa3"
if [[ $mode == quick ]]; then
  echo 'QUICK PASS: byte manifests, six legacy results, 120 qualification and 40 pilot boots.'
  echo 'Quick mode does not decode the full-size formal, control, development or legacy batches.'
  exit 0
fi
verify pack_data restore "$e/deployment/rebuild" "$scratch/rebuild"
verify smoke "$scratch/rebuild" --clean-replay "${snapshot[@]}"
if [[ $mode == all ]]; then
  verify prior "$scratch/prior"
fi
verify archive dev "$scratch/development.json"
cmp "$scratch/development.json" "$e/development.json"
if [[ $mode == all ]]; then
  echo "[$(date -u +%T)] historical regressions including expected failures"
  if ! bash "$t/history.sh" >"$scratch/history.log" 2>&1; then
    tail -45 "$scratch/history.log" >&2
    exit 1
  fi
  grep -E '^(Verified|matched)' "$scratch/history.log"
fi
dirs=()
for n in chain quiet periodic hot r8-ext r9-ext r8-fifo r9-fifo; do
  verify pack_data restore "$e/formal/$n" "$scratch/$n"
  dirs+=("$scratch/$n/formal-$n")
done
verify pack_data restore "$e/held" "$scratch/held"
verify custody "$q" --data "$scratch" "${snapshot[@]}"
verify stats "$scratch/report" --all "${dirs[@]}"
verify recount --report "$scratch/report" "${dirs[@]}"
diff -rq "$scratch/report" "$e/report"
verify order_check "$scratch/chain/formal-chain" "$scratch/chain-order.csv"
cmp "$scratch/chain-order.csv" "$e/analyses/chain-order.csv"
verify order_check "$scratch/quiet/formal-quiet" "$scratch/quiet-order.csv"
cmp "$scratch/quiet-order.csv" "$e/analyses/quiet-order.csv"
verify stream_order "$scratch/stream-order" "$scratch/periodic/formal-periodic" "$scratch/hot/formal-hot"
diff -rq "$scratch/stream-order" "$e/analyses/stream-order"
verify reader_order "$scratch/reader-order.csv" "${dirs[@]:4}"
cmp "$scratch/reader-order.csv" "$e/analyses/reader-order.csv"
verify control_stats "$scratch/held/control" "$scratch/control-report"
diff -rq "$scratch/control-report" "$e/control-report"
if [[ -d "$scratch/held/control/resumed" ]]; then
  verify check_segments "$scratch/control-report"
fi
verify recovery "$scratch/held/control" "$scratch/control-recovery.json"
cmp "$scratch/control-recovery.json" "$e/analyses/control-recovery.json"
verify verify_decisions "$scratch/held/control" "$q/pilotB" "$scratch/control-check.csv"
cmp "$scratch/control-check.csv" "$e/analyses/control-check.csv"
verify illustrations
verify plot_chain --folder "$scratch/report"
verify plot_stream --folder "$scratch/report"
verify plot_readers --folder "$scratch/report"
verify clock_domains "$scratch/domains" "${dirs[@]}" --control "$scratch/held/control"
diff -rq "$scratch/domains" "$e/analyses/domains"
verify review_tables "$scratch/tables" "$scratch/report" "$scratch/control-report"
diff -rq "$scratch/tables" docs/proj63/kernadapt-cooperation/tables
if [[ $mode == data ]]; then
  echo 'DATA PASS: current raw records and decisions match. Git provenance and historical replays excluded.'
else
  echo 'FULL PASS: raw records agree with the complete registered tables and control decisions.'
fi
