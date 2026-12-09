#!/usr/bin/env bash
# Application transfer screen; preserve every boot, including clock failures.
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
lab=/home/zhoujingyi/proj63-vm-stage1
out=${1:?fresh output directory}
mkdir "$out"
base=$lab/rq-gate-ablation-1210
sql=$lab/sqlite-service-1208.zbuYAhem/dev/usr
python3 "$p/sqlite-completion.py" "$lab/spare-aware-1210/service.c" "$out/fixture.c"
gcc -static -O2 -pthread -I"$p" -I"$sql/include" "$out/fixture.c" "$sql/lib/x86_64-linux-gnu/libsqlite3.a" -ldl -lm -o "$out/fixture" > "$out/build.log" 2>&1
f=$lab/http-epoll.jyRXpu/frozen-inputs
for block in 1 2; do
    groups=ef
    loads=(busy spare)
    if [[ $block == 2 ]]; then groups=fe; loads=(spare busy); fi
    for load in "${loads[@]}"; do
        flock /tmp/proj63-dec9-perf.lock python3 "$base/driver/pi-completion/boot.py" --progress "$base/tool/scx_lockcoop" --lab "$lab" --kernel "$f/kernels/slow-pi" --base "$lab/phase4-sql.N1z0Nk/root.cpio" --generator "$f/db/build-native/usr/gen_init_cpio" --fixture "$out/fixture" --candidate "$lab/completion-sched.XKVwQk/tool/scx_lockcoop" --senior "$lab/phase1-final.TBtum6/orig-tool/scx_lockcoop" --next "$lab/helper-v2.MgClgE/tool/scx_lockcoop" --out "$out/block-$block-$load-on-screen" --settle-clock --groups "$groups"
        python3 "$p/sqlite-result-audit.py" "$out/block-$block-$load-on-screen" > "$out/$block-$load.csv"
    done
done
