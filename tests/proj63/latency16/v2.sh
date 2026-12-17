#!/bin/bash
# Reuse a frozen arm only after checking its effective sources and commands.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=results/dec16
e=evidence/proj63/2026-12-16-latency/checks
export SEPARATE_LINES=1
args=$(PYTHONPATH=$t python3 -B - <<'PY'
from study import v2
import re
spec=v2()
names=[spec[key] for key in ('diagnostic','ordinary','service','extra','aged','plain')]
assert all(re.fullmatch('[a-z0-9-]+',name) for name in names)
print(','.join(spec['patches']),*names)
PY
)
read -r keys diag ordinary service extra aged plain <<<"$args"
check_diag() {
 python3 -B "$t/checked.py" "$r/raw/$diag" --tiers
 PYTHONPATH=$t python3 -B - "$r/images/$diag/C" "$keys" <<'PY'
from pathlib import Path
from candidate import compose
import sys,json
d=Path(sys.argv[1])
keys=sys.argv[2].split(',')
manifest=json.loads((d/'candidate.json').read_text())
expected=compose(keys,32,True,release_probe=True,wake=True,
                 count=bool({'41','42'} & set(keys)),poll='43' in keys)
if manifest!=expected: raise ValueError('diagnostic core does not match the selected series')
if '~22.04.5)' not in (d/'compile.h').read_text():raise ValueError('compiler drift')
PY
 (cd "$r/images/$diag/C" && sha256sum --quiet -c SHA256SUMS)
}
verify_timing() {
 PYTHONPATH=$t python3 -B - "$@" <<'PY'
import sys
from study import V2,image_paths,check,validate
from series import sha
from verify_images import verify
for name in ('v2main','v2multi',*sys.argv[1:]):
 arms=V2[name][0]
 paths=image_paths(arms,name)
 plan=dict(images={k:str(v) for k,v in paths.items()},sha256={k:sha(v) for k,v in paths.items()})
 images=verify(plan)
 validate(plan,images,arms,name)
 if name=='v2main':
  candidate=images['C']['candidate']
 else:
  check(candidate==images['C']['candidate'],'different candidate in extra-medium runs')
 print(name,*(k+'='+v[:12] for k,v in plan['sha256'].items()))
PY
}
case $1 in
 check)
  if [[ ! -d $r/raw/$diag ]]; then
   "$t/trials.sh" diag "$diag" "$keys" 3 protected stress-tier
  fi
  check_diag
  ;;
 build)
  check_diag
  if [[ ! -d $r/images/$ordinary/C ]]; then "$t/trials.sh" time "$ordinary" "$keys" 0;fi
  if [[ ! -d $r/images/$service/C ]]; then "$t/trials.sh" time "$service" "$keys" 3;fi
  if [[ ! -d $r/images/$extra/C ]]; then "$t/trials.sh" aged "$extra" "$keys" 0 1 0;fi
  verify_timing
  ;;
 policy)
  check_diag
  [[ ,$keys, == *,38,* ]]
  if [[ ! -d $r/images/$aged/C ]]; then "$t/trials.sh" aged "$aged" "$keys" 1 1 0;fi
  if [[ ! -d $r/images/$plain/C ]]; then "$t/trials.sh" aged "$plain" "$keys" 1 0 0;fi
  verify_timing v2aged v2plain
  ;;
 verify) check_diag;verify_timing ;;
 core)
  # No benchmark object in this image. It is built and inspected, never installed.
  exec 8>>"$r/series.lock"
  flock 8
  dest=$r/images/v2-core/C
  test ! -e "$dest"
  test ! -e "$r/v2-core.log"
  CORE_ONLY=1 SERIES="$keys" "$t/build.sh" C >"$r/v2-core.log" 2>&1
  mkdir -p "$dest"
  cp "$r/obj-C"/{.config,System.map,include/generated/compile.h,arch/x86/boot/bzImage,p63-core-members.txt} "$dest"
  cp "$r/C/.candidate.json" "$dest/candidate.json"
  (cd "$dest" && sha256sum .config System.map bzImage candidate.json compile.h p63-core-members.txt >SHA256SUMS && sha256sum --quiet -c SHA256SUMS)
  cmp "$dest/candidate.json" "$r/images/$ordinary/C/candidate.json"
  cmp "$dest/.config" "$r/images/$ordinary/C/.config"
  cmp "$dest/compile.h" "$r/images/$ordinary/C/compile.h"
  cp "$dest/candidate.json" "$e/v2-core.json"
  cp "$dest/SHA256SUMS" "$e/v2-core.sha256"
  cp "$dest/p63-core-members.txt" "$e/v2-core-members.txt"
  cp "$dest/.config" "$e/v2-core.config"
  tail -2 "$r/v2-core.log"
  ;;
 *) exit 2 ;;
esac
