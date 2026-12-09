#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
repo=$(git -C "$p" rev-parse --show-toplevel)
d=${1:?fresh build directory}
mkdir -p "$d/srcroot"
src=src/lockcoop/src/sched_ext
git -C "$repo" archive 2bb29b3 "$src" | tar xf - -C "$d/srcroot"
cd "$d/srcroot/$src"
echo 'ebc8a984aecef382343612a6863769041ad7b5ae56fc577c983dadcc662a8785  scx_lockcoop.bpf.c' | sha256sum -c -
echo '89a584208a697edaefa68ca827d50bbc469ac6acdccb2963ffca273df6fdfe02  scx_lockcoop.c' | sha256sum -c -
python3 - <<'PY'
from pathlib import Path
p=Path("scx_lockcoop.bpf.c")
s=p.read_text()
needle="void BPF_STRUCT_OPS(lockcoop_dispatch"
s=s.replace(needle,"const volatile bool empty_urgent_fast;\n"+needle)
needle="\t\ttid = slot->tid;\n\t\tcause = slot->cause;"
assert s.count(needle)==1
s=s.replace(needle,"\t\ttid = slot->tid;\n\t\tif (empty_urgent_fast && !tid)\n\t\t\tgoto shared_dispatch;\n\t\tcause = slot->cause;")
needle="\n\tscx_bpf_dsq_move_to_local(SHARED_DSQ);\n}"
assert s.count(needle)==1
p.write_text(s.replace(needle,"\nshared_dispatch:"+needle))
p=Path("scx_lockcoop.c")
s=p.read_text()
needle="\tskel->rodata->pi_helper_shared ="
assert s.count(needle)==1
p.write_text(s.replace(needle,'''    const char *fast_empty=getenv("LOCKCOOP_EMPTY_URGENT_FAST");
    skel->rodata->empty_urgent_fast = fast_empty && !strcmp(fast_empty,"1");
    printf("EMPTY_URGENT_FAST enabled=%u\\n",skel->rodata->empty_urgent_fast);
'''+needle))
PY
bash "$repo/tests/proj63/route-stage1/build-tool.sh" "$d/srcroot" /home/zhoujingyi/wsl-sched-ext-6.18.58.1/source/tools/sched_ext "$d/tool"
