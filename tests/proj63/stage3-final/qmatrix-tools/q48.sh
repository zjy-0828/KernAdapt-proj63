#!/bin/bash
# SPDX-License-Identifier: MIT
set -Eeuo pipefail
export S=$HOME/ka-stage3-1220 PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 LC_ALL=C
D=$(realpath "$(dirname "$0")")
A=$S/qjoint/team4
L=$S/qjoint/lab
[[ $# == 1 && $1 =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]*$ ]]
[[ /proc/$$/fd/9 -ef "$HOME/.cache/kernadapt-proj63/host-heavy.lock" ]] && flock -xn 9 || exit 75
(cd "$L/linux"; sha256sum --quiet -c "$D/q.sha256"; sha256sum --quiet -c "$L/functional.sha256")
test -f "$L/Makefile.F"
test -s "$S/busy.cpio"
mkdir -p "$A"
set -C
python3 -IB "$D/audit-q.py" "$S" > "$A/$1.before.json"
python3 -IB - "$A/$1.before.json" "$D/plan" > "$A/$1.pending" <<'PY'
import json,sys
x=json.load(open(sys.argv[1]))['summary']
plan=open(sys.argv[2]).read().splitlines()
assert len(set(plan))==len(plan)==x['planned']==48 and set(x['missing'])<=set(plan)
assert not x['invalid_replays'] and not x['older_fixture_passes_excluded']
for arm in plan:
    if arm in x['missing']: print(arm)
PY
mapfile -t todo < "$A/$1.pending"
if (( ${#todo[@]} )); then
    bash "$D/matrix-q.sh" "$1" "${todo[@]}"
fi
python3 -IB "$D/audit-q.py" "$S" --complete > "$A/$1.final.json"
python3 -IB - "$A/$1.final.json" <<'PY'
import json,sys
s=json.load(open(sys.argv[1]))['summary']
print(json.dumps(s,indent=2))
assert s['completed'] and s['covered']==48 and s['negative_boot'] and s['ww_covered']==8
assert (s['blocks'],s['cancels'],s['held_typed_waits'],s['positive_mutations'])==(28800,43200,9600,456)
assert len(s['ww_pairs'])==4 and all(x['mutex_pi_only'] and x['same_host'] for x in s['ww_pairs'].values())
PY
