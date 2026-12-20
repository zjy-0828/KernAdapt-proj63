#!/bin/bash
# SPDX-License-Identifier: MIT
# Caller may pass an already locked fd 9. No changes to the project or old labs.
set -euo pipefail
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
root=$HOME/ka-stage3-1220
repo=$root/final-repo
lock=$HOME/.cache/kernadapt-proj63/host-heavy.lock
if [[ ! /proc/self/fd/9 -ef "$lock" ]]; then exec 9>>"$lock"; fi
flock -xn 9 || exit 75
mode=${1:-all}
tag=${2:-udfq01}
[[ $tag =~ ^udfq[0-9]{2,4}$ ]]
base=$root/$tag
full=$base/team1/full
d=$full/pairQ
case $mode in
    all|build) mkdir "$base";;
    resume|replay) test -f "$d/seal.json";;
    *) exit 64;;
esac
cd "$base"
run=$(mktemp -d "$base/log-XXXXXXXX")
echo "$run"
exec > >(tee "$run/controller.log") 2>&1
trap 'echo $? > "$run/rc"; date -Is > "$run/end"' EXIT
date -Is > "$run/start"
cat /proc/sys/kernel/random/boot_id > "$run/host-boot"
if [[ $mode == all || $mode == build ]]; then
    mkdir -p "$full" results u01-reader u01-spin
    ln -s "$repo" repo
    git -C repo rev-parse HEAD > revision
    git -C repo status --porcelain > status
    test ! -s status
    cp "$root/results/stage3.udf" results/
    for arm in reader spin; do cp "$root/u01-$arm/.config" "u01-$arm/"; done
    orig=repo/tests/proj63/stage3-lab/team1
    cp "$orig/replay42.py" team1/
    cp "$orig/full/"{build2.sh,drive.py,compose2.py} "$full/"
    cp "$root/qbuild/spec/P/"{arm.patch,rwsem.c,rwbase_rt.c} .
    cat > inputs.sha256 <<'HASH'
b704c54ee56922983d69ae7afe2ec62cd54c4c196f22a438de24eee1178d71f4  arm.patch
e5a242954042190bb363c00150c9e7bdfa5d1cb8ebcaf3f159b240191fb43a5e  rwsem.c
95814409616758bba3acf89fb04f3d1ade0fa1f3049af18ac94d5d1d1c327a8d  rwbase_rt.c
17cf2516875b81654ab346879355b337a88d2e7395557827f3d53389520ee901  team1/full/build2.sh
e3b3d0e2bf6b920068dcae00312a2426779dac0a024b2162a4c54a7e580c5a41  team1/full/drive.py
aaf14e601e9682f8c516347efa32d1f95ed5753bfd9c538dc17359070e391275  team1/full/compose2.py
17ba5507851bb12cb98f5fd1d1a7e34c464f96698fb585973a7ecc8705ccf8b3  team1/replay42.py
537e737b1f5c1876d3c385a5044228834c48f0debbb6674515e752ce8641573c  results/stage3.udf
HASH
    sha256sum -c inputs.sha256
    cp -a --reflink=auto "$root/candidate" candidate
    cp candidate/functional.sha256 R.sha256
    (
        cd candidate/linux
        sha256sum -c "$base/R.sha256"
        patch --batch --forward --fuzz=0 -p1 < "$base/arm.patch"
        cmp kernel/locking/rwsem.c "$base/rwsem.c"
        cmp kernel/locking/rwbase_rt.c "$base/rwbase_rt.c"
        sed 's/^1d9b6ca7595bb3d8bbe75d46124e8d7531357c2e9a7e009d85da9dc7ed68953b  kernel\/locking\/rwsem.c$/e5a242954042190bb363c00150c9e7bdfa5d1cb8ebcaf3f159b240191fb43a5e  kernel\/locking\/rwsem.c/' "$base/R.sha256" > ../functional.sha256
        sha256sum -c ../functional.sha256
    )
    sha256sum revision R.sha256 candidate/functional.sha256 inputs.sha256 u01-{reader,spin}/.config > binding.sha256
    bash "$full/build2.sh" pairQ
fi
sha256sum -c binding.sha256
sha256sum -c inputs.sha256
cmp "$d/revision" revision
cmp "$d/functional.sha256" candidate/functional.sha256
test ! -s "$d/worktree"
for arm in reader spin; do
    test ! -s "$d/$arm/worktree"
    cmp "$d/$arm/rwsem.c" rwsem.c
    cmp "$d/$arm/rwbase_rt.c" rwbase_rt.c
    cmp "$d/$arm/.config" "$root/team1/full/pair02/$arm/.config"
done
if [[ $mode == build ]]; then exit 0; fi
if [[ $mode != replay ]]; then
    python3 -IB "$d/src/drive.py" --run --pairs 20 > "$run/run.json"
fi
python3 -IB "$d/src/drive.py" --replay --pairs 20 > "$run/replay.json"
if [[ $mode != replay ]]; then cmp "$run/run.json" "$run/replay.json"; fi
python3 -IB - "$run/replay.json" <<'PY'
import sys,json
r=json.load(open(sys.argv[1]))
if not r["strict_20_each"] or r["counts"] != {"reader":20,"spin":20} or len(r["results"])!=40:
    raise SystemExit("incomplete verification")
print("strict_20_each",r["counts"],"wall_clock_anomalies",r["wall_clock_anomalies"],"manifest",r["manifest"])
PY
