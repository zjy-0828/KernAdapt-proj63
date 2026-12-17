#!/bin/bash
# Guest-only AI-assisted repro of post-baseline test arms. Called from repository root.
# Reserve the same host for builds and single diagnostics as for latency series.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
mkdir -p "$r"
base=01,02,03,04,05,08,09,10,11,12,13,14,16,17
export OWNER_TRACE=0 JOIN_TRACE=0 DISPATCH_TRACE=0 GRANT_TRACE=0 AGED_ONCE=0 CLOCK_LOCAL=1 EVENTS=0 ADMIT_WATCH=0 EXTRA_MEDIUM=0 LOCAL_CASE=0 DIAG=0 RELEASE_CHECK=0 SERVICE=0 SERIES=$base POLL_US=32
mode=$1 name=$2
[[ $name =~ ^[a-zA-Z0-9-]+$ ]]
exec 8>>"$r/series.lock"
flock 8
build_variant() {
 local arm=$1 snapshot=$2
 test ! -e "$r/images/$snapshot/$arm"
 test ! -e "$r/$arm.$snapshot.log"
 "$t/build.sh" "$arm" >"$r/$arm.$snapshot.log" 2>&1 || {
  grep -m4 -C1 -E 'error:|undefined reference' "$r/$arm.$snapshot.log" || true
  tail -6 "$r/$arm.$snapshot.log"
  return 1
 }
 "$t/freeze.sh" "$arm" "$snapshot"
 tail -1 "$r/$arm.$snapshot.log"
}
inspect_guest() {
 local variant=$1 expected=$2 diagnostic=$3
 local output=$r/raw/$variant
 local extra='p63.check=1 p63.guard=1 p63.assistcheck=1 p63.admit=1 p63.mixedcheck=1 p63.chaincheck=1'
 if [[ ,$SERIES, == *,35,* ]]; then extra="$extra p63.peercheck=1"; fi
 if [[ ,$SERIES, == *,36,* ]]; then extra="$extra p63.wakecheck=1 p63.wakecancel=1"; fi
 if [[ ,$SERIES, == *,39,* ]]; then extra="$extra p63.wakeidle=1"; fi
 if [[ ,$SERIES, == *,43,* ]]; then extra="$extra p63.spincheck=1"; fi
 if [[ ,$SERIES, == *,46,* ]]; then extra="$extra p63.latecheck=1"; fi
 if [[ ,$SERIES, == *,48,* ]]; then extra="$extra p63.ordercheck=1"; fi
 if [[ ,$SERIES, == *,50,* ]]; then extra="$extra p63.gatecheck=1"; fi
 local countmode=0
 if [[ ,$SERIES, == *,41,* ]]; then countmode=1; fi
 if [[ ,$SERIES, == *,42,* ]]; then countmode=$((countmode+2)); fi
 if ((countmode)); then extra="$extra p63.countcheck=$countmode"; fi
 if [[ $diagnostic == stress* ]]; then extra="$extra p63.fair=1"; fi
 if [[ $expected != none ]]; then extra="$extra p63.release=1"; fi
 python3 -B "$t/boot.py" "$r/images/$variant/C/bzImage" "$output" \
  "$extra p63.n=32 p63.u=64 p63.warm=8 p63.mask=0xfffffff" --timeout 90 || {
   grep -E 'FAIL|BUG:|WARNING:|panic' "$output/serial.log" |tail -8 || true
   tail -8 "$output/serial.log"
   return 1
  }
 local log="$output/serial.log"
 if [[ ,$SERIES, == *,35,* ]]; then grep -q 'P63PEER PASS' "$log"; fi
 if [[ ,$SERIES, == *,36,* ]]; then
  grep -q 'P63WAKE PASS' "$log"
  grep -q 'P63WAKECANCEL PASS' "$log"
 fi
 if [[ ,$SERIES, == *,39,* ]]; then
  grep -q 'P63WAKEIDLE PASS jobs=0 cases=5' "$log"
 fi
 if [[ ,$SERIES, == *,43,* ]]; then grep -q 'P63SPIN PASS' "$log"; fi
 if [[ ,$SERIES, == *,46,* ]]; then
  late_cases=5
  if [[ ,$SERIES, == *,51,* ]]; then late_cases=8; fi
  grep -q 'P63LATE PASS' "$log"
  test "$(grep -c 'P63LATE case=.*restored=1 exclusive=1 reusable=1' "$log")" = "$late_cases"
 fi
 if [[ ,$SERIES, == *,48,* ]]; then
  grep -q 'P63ORDER PASS' "$log"
  test "$(grep -c 'P63ORDER typed=.*no_service=1 restored=1 reusable=1' "$log")" = 6
 fi
 if [[ ,$SERIES, == *,55,* ]]; then
  test "$(grep -c 'P63SELECT typed=.*jobs=0 restored=1 reusable=1' "$log")" = 6
 fi
 if [[ ,$SERIES, == *,59,* && $expected != none ]]; then
  test "$(grep -c 'P63NOTIFY .*peer=3 fallback=1 stopped=1' "$log")" = 2
 fi
 if [[ ,$SERIES, == *,60,* && $expected != none ]]; then
  test "$(grep -c 'P63NOTIFY .*before_wait=1 consumed=1 stopped=1' "$log")" = 2
 fi
 if [[ ,$SERIES, == *,58,* && $expected != none ]]; then
  grep -q 'P63LATEOWNER parked=0 retry=1 restored=1 clean=1 reusable=1' "$log"
  grep -q 'P63LATEOWNER parked=1 retry=0 restored=1 clean=1 reusable=1' "$log"
 fi
 if [[ ,$SERIES, == *,53,* ]]; then
  grep -q 'P63TAG stale=1 rc=-4 restored=1 reusable=1' "$log"
 fi
 if [[ ,$SERIES, == *,54,* ]]; then
  precount_cases=2
  if [[ ,$SERIES, == *,39,* ]]; then precount_cases=4; fi
  test "$(grep -c 'P63PRECOUNT .*early=1 count_wait=0 restored=1 reusable=1' "$log")" = "$precount_cases"
 fi
 if [[ ,$SERIES, == *,52,* ]]; then
  test "$(grep -c 'P63EAGER .* jobs=1 restored=1 exclusive=1' "$log")" = 4
 fi
 if [[ ,$SERIES, == *,50,* ]]; then
  grep -q 'P63GATE PASS' "$log"
  test "$(grep -c 'P63GATE case=.*restored=1 reusable=1' "$log")" = 9
 fi
 if ((countmode)); then
  grep -q 'P63COUNT PASS' "$log"
  grep -q 'P63COUNT cancel parked=1 writer_nv=.* restored=1 reusable=1' "$log"
 fi
 for key in CHECK GUARD CHAIN ASSIST ADMIT MIXED; do grep -q "P63$key PASS" "$log"; done
 if [[ $expected != none ]]; then
  grep -E "P63REL PASS mode=$expected rounds=32 parked=32 $([[ $expected == exposed ]] && echo exposed=32 || echo 'exposed=0 protected=32')" "$log"
 fi
 if [[ $diagnostic == stress* ]]; then
  grep -q 'P63FAIR DONE' "$log"
  grep 'P63FAIR case' "$log"
  test "$(grep -c 'P63FAIR case.*loaded=1 .*both=1 restored=1 exclusive=1' "$log")" == 6
 fi
 if [[ $diagnostic == stress-tier ]]; then
  local tier=$r/raw/$variant-tiers
  python3 -B "$t/boot.py" "$r/images/$variant/C/bzImage" "$tier" \
    'p63.tiers=1 p63.n=32 p63.u=64 p63.warm=8 p63.mask=0xfffffff' --timeout 90
  grep 'P63TIERS case' "$tier/serial.log"
  grep -q 'P63TIERS DONE' "$tier/serial.log"
  # Retain the pre-fix counterexample. Require all four cases for the fix.
  if [[ ,$SERIES, == *,30,* ]]; then
   test "$(grep -c 'P63TIERS case.*loaded=1 .*both=1 restored=1 exclusive=1 timeout=0' "$tier/serial.log")" == 4
  fi
  python3 -B "$t/general_check.py" --diagnostic "$tier" >"$tier/checked.json"
  python3 -c 'import json, sys; sys.exit(not json.load(open(sys.argv[1]))["boots"][0]["rows_ok"])' "$tier/checked.json"
 fi
 python3 -B "$t/general_check.py" --diagnostic "$output" >"$output/checked.json"
 python3 - "$output/checked.json" <<'PY'
import json, sys
r=json.load(open(sys.argv[1]))['boots'][0]
if not r['rows_ok']:
    raise SystemExit('diagnostic row replay failed')
print('Diagnostic invariants verified',r['path'])
PY
}
case $mode in
 release)
  [[ $name == notify ]]
  export SEPARATE_LINES=1
  SERIES=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,)
  build_variant N separate
  build_variant P separate
  build_variant C notify
  SERVICE=3 build_variant C notify-service
  ;;
 refresh|refresh-xm)
  export SEPARATE_LINES=1
  SERIES=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,)
  if [[ $mode == refresh-xm ]]; then EXTRA_MEDIUM=1;fi
  for ref in N P C;do build_variant "$ref" "$name";done
  if [[ $mode == refresh ]];then SERVICE=3 build_variant C "$name-service";fi
  ;;
 owner-trace)
  SERIES=$3 OWNER_TRACE=1 EXTRA_MEDIUM=1
  build_variant C "$name"
  ;;
 join-probe)
  SERIES=$3 JOIN_TRACE=1 SERVICE=3
  build_variant C "$name"
  ;;
 dispatch)
  SERIES=$3 DISPATCH_TRACE=1 SERVICE=3
  build_variant C "$name"
  ;;
 aged)
  SERIES=$3 AGED_ONCE=$4 EXTRA_MEDIUM=$5 GRANT_TRACE=$6
  build_variant C "$name"
  ;;
 watch)
  SERIES=$3 ADMIT_WATCH=1 DIAG=1
  build_variant C "$name"
  ;;
 extra)
  export EXTRA_MEDIUM=1
  build_variant N "$name"
  build_variant P "$name"
  build_variant C "$name"
  SERIES=$3 build_variant C "$name-final"
  ;;
 backend)
  export SEPARATE_LINES=1
  build_variant B "$name"
  ;;
 aligned)
  export SEPARATE_LINES=1
  build_variant N "$name"
  build_variant P "$name"
  build_variant C "$name"
  ;;
 controls)
  DIAG=1
  build_variant N "$name"
  build_variant P "$name"
  ;;
 suite)
  for arm in N O B P C; do build_variant "$arm" "$name"; done
  SERVICE=3 build_variant C "${3:-$name-service}"
  ;;
 diag)
  SERIES=$3 SERVICE=$4 DIAG=1
  [[ $5 == none ]] || RELEASE_CHECK=1
  build_variant C "$name"
  inspect_guest "$name" "$5" "${6:-quick}"
  ;;
 time)
  SERIES=$3 SERVICE=$4
  build_variant C "$name"
  ;;
 trace)
  SERIES=$3 SERVICE=$4 EVENTS=1
  build_variant C "$name"
  masks=(0x165e4e 0xf101000)
  if [[ ,$SERIES, == *,25,* ]]; then masks+=(0x8); fi
  if [[ ,$SERIES, == *,28,* ]]; then masks+=(0x200 0x20000); fi
  for mask in "${masks[@]}"; do
   n=8; w=2
   if [[ $mask == 0x8 ]]; then n=64; w=8; fi
   if [[ $mask == 0x200 || $mask == 0x20000 ]]; then n=128; w=16; fi
   out=$r/raw/$name-$mask
   python3 -B "$t/boot.py" "$r/images/$name/C/bzImage" "$out" \
    "p63.n=$n p63.u=16 p63.warm=$w p63.mask=$mask p63.short=320000 p63.long=960000 p63.med=2400000" --timeout 155
   python3 -B "$t/events.py" "$out" "$r/$name-replay-$mask"
  done
  ;;
 *) exit 2 ;;
esac
