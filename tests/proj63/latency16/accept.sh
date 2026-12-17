#!/bin/bash
# Local-only release verification or fresh cold boots. Existing data are immutable.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=$PWD/results/dec16
e=$PWD/evidence/proj63/2026-12-16-latency
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$r"
dest=$(mktemp -d "$r/recheck-XXXXXXXX")
prefix=$(basename "$dest")-
echo "Verification directory: results/dec16/$(basename "$dest")"
low() { taskset -c 30 python3 -B "$@"; }
verify_six() {
 local file
 low "$t/review/six.py" "$dest/six" >"$dest/six-audit.txt"
 for file in "$e/acceptance/six/"*;do
  cmp "$dest/six/$(basename "$file")" "$file"
 done
 head -2 "$dest/six/six-review.txt"
 low "$t/showcase.py" "$dest"
 for file in showcase.md showcase.csv showcase.svg;do
  cmp "$dest/$file" "$e/acceptance/$file"
 done
 echo "All six native comparisons match the independently computed results."
}
verify_saved() {
 local name src
 for name in brief final extra stress readerorder mutexowner readerexit accept backend main short v5; do
  src=$e/$name/raw.sha256
  (cd "$r" && taskset -c 30 sha256sum -c --quiet "$src")
  echo "verified $name"
 done
 for src in "$e/checks/selected-raw.sha256" "$e/checks/disabled-raw.sha256" "$e/acceptance/csv.sha256";do
  (cd "$r" && taskset -c 30 sha256sum -c --quiet "$src")
 done
 (cd "$r/images/selected-core/C" && sha256sum -c --quiet "$e/checks/selected-core.sha256")
 low "$t/checked.py" "$r/raw/selected-diag" --tiers
 low "$t/checked.py" "$r/raw/notify-cancel"
 low "$t/general_check.py" --diagnostic "$r/raw/selected-diag" \
       "$r/raw/selected-diag-tiers" "$r/raw/notify-cancel" >"$dest/regression.json"
 low - "$dest/regression.json" <<'PY'
import json,sys
from pathlib import Path
boots=json.loads(Path(sys.argv[1]).read_text())['boots']
if len(boots)!=3 or not all(b['rows_ok'] for b in boots):
    raise SystemExit('diagnostic replay failed')
print('Diagnostic raw replays',len(boots),'consistent')
PY
 test "$(grep -c 'P63FAIR case .*loaded=1 .*both=1 restored=1 exclusive=1' "$r/raw/selected-diag/serial.log")" = 6
 test "$(grep -c 'P63TIERS case .*loaded=1 .*both=1 restored=1 exclusive=1 timeout=0' "$r/raw/selected-diag-tiers/serial.log")" = 4
 for src in "$r/raw/selected-diag/serial.log" "$r/raw/notify-cancel/serial.log";do
  for testname in CHECK GUARD CHAIN WAKE MIXED ADMIT ASSIST;do
   grep -q "P63$testname PASS" "$src"
  done
  grep -q 'P63REL PASS mode=protected rounds=32 parked=32 exposed=0 protected=32' "$src"
  test "$(grep -c 'P63ASSIST cycle=4 pair=19,49 chain=19,19 readers=89,89 .*stopped=1' "$src")" = 4
 done
 src="$r/raw/notify-cancel/serial.log"
 grep -q 'P63WAKECANCEL case=3 phase=0 pending=1 rc=-4 drained=1 .*restored=1 reusable=1' "$src"
 grep -q 'P63WAKECANCEL case=4 phase=1 pending=1 rc=0 drained=1 .*restored=1 reusable=1' "$src"
 echo "Recovery, exclusion, service, progress and pending wakes verified."
 low "$t/disabled.py"
 low "$t/review/from_git.py"
 low "$t/review/fixed.py" --export "$dest/fixed"
 for src in requests.csv.gz serial.jsonl.gz;do
  cmp <(gzip -cd "$dest/fixed/$src") <(gzip -cd "$e/acceptance/fixed/$src")
 done
 low "$t/review/fixed.py"
 verify_six
 low "$t/stress_recheck.py" >"$dest/stress-review.txt"
 cmp "$dest/stress-review.txt" "$e/stress/report-verification.txt"
 tail -4 "$dest/stress-review.txt"
 low "$t/review/release.py" "$dest/independent" |tee "$dest/independent.txt"
 low "$t/acceptance.py" "$dest"
 for src in latency.csv effects.csv key-cases.csv key-effects.csv quality.csv primary.md service.md distribution.md qualified.md;do
  cmp "$dest/$src" "$e/acceptance/$src"
 done
 low "$t/figures.py" "$dest"
 for src in primary.svg service.svg;do cmp "$dest/$src" "$e/acceptance/$src";done
 cat "$dest/primary.md" "$dest/service.md"
 echo "All release data, paired changes and timing flags match."
}
fresh() {
 local name mode
 test -r /dev/kvm && test -w /dev/kvm || { echo 'Need usable KVM in the local guest launcher' >&2; exit 2; }
 for name in stress extra backend accept;do
  for mode in check run;do
   taskset -c 28,30 python3 -B "$t/study.py" "$name" "$mode" --prefix "$prefix"
  done
  low "$t/independent.py" "$r/$prefix$name-check" "$r/$prefix${name}12" \
      "$r/independent-$prefix$name" --stats "$r/$prefix${name}12-stats"
 done
 low "$t/showcase.py" "$dest" --prefix "$prefix"
 low "$t/acceptance.py" "$dest" --studies stress extra accept --prefix "$prefix"
 low "$t/figures.py" "$dest"
 cat "$dest/primary.md" "$dest/service.md"
}
case ${1:-verify} in
 verify) verify_saved ;;
 six) verify_six ;;
 kvm) fresh ;;
 clean-kvm)
  # Only intended for a clean repository without a previous experiment tree.
  for name in separate notify notify-service selected-diag release-off xm1 xm1-final; do
   test ! -e "$r/images/$name" || { echo "Already have $name, use kvm for existing images" >&2; exit 2; }
  done
  series=$(cut -c1-2 kernel/patches/latency16/series|paste -sd,)
  SEPARATE_LINES=1 "$t/trials.sh" diag selected-diag "$series" 3 protected stress-tier
  "$t/trials.sh" release notify
  "$t/trials.sh" backend separate
  SEPARATE_LINES=1 "$t/trials.sh" extra xm1 "$series"
  "$t/disabled.sh"
  fresh
  ;;
 *) echo "Usage: $0 [verify|six|kvm|clean-kvm]" >&2; exit 2 ;;
esac
echo "Results: results/dec16/$(basename "$dest")"
