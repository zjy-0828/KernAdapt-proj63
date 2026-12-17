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
echo "New results: $dest"
low() { taskset -c 30 python3 -B "$@"; }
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
 low "$t/disabled.py"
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
 for name in stress accept;do
  for mode in check run;do
   taskset -c 28,30 python3 -B "$t/study.py" "$name" "$mode" --prefix "$prefix"
  done
  low "$t/independent.py" "$r/$prefix$name-check" "$r/$prefix${name}12" \
      "$r/independent-$prefix$name" --stats "$r/$prefix${name}12-stats"
 done
 low "$t/acceptance.py" "$dest" --studies stress accept --prefix "$prefix"
 low "$t/figures.py" "$dest"
 cat "$dest/primary.md" "$dest/service.md"
}
case ${1:-verify} in
 verify) verify_saved ;;
 kvm) fresh ;;
 clean-kvm)
  # Only intended for a clean repository without a previous experiment tree.
  for name in separate notify notify-service selected-diag release-off; do
   test ! -e "$r/images/$name" || { echo "Already have $name, use kvm for existing images" >&2; exit 2; }
  done
  series=$(cut -c1-2 kernel/patches/latency16/series|paste -sd,)
  SEPARATE_LINES=1 "$t/trials.sh" diag selected-diag "$series" 3 protected stress-tier
  "$t/trials.sh" release notify
  "$t/disabled.sh"
  fresh
  ;;
 *) echo "Usage: $0 [verify|kvm|clean-kvm]" >&2; exit 2 ;;
esac
echo "Result path: $dest"
