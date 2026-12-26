#!/usr/bin/env bash
set -euo pipefail
repo=$(pwd)
stage=$(realpath "${1:?phase 4 typed kernel lab}")
fast=$(realpath "${2:?candidate mutex kernel lab}")
out=$(realpath -m "${3:?new lab}")
mkdir "$out"
cp -a --reflink=auto "$stage/source" "$out/source"
s="$out/source"
b="$out/build"
mkdir "$b"
cp "$stage/build-on/.config" "$b/.config"
patch --batch -p1 -d "$s" < "$repo/kernel/patches/proj63/ordinary-mutex-pi.patch"
patch --batch -p1 -d "$s" < "$repo/kernel/patches/proj63/ordinary-mutex-typed-slowpath.patch"
cp "$fast/source/kernel/locking/proj63_route_probe.c" "$s/kernel/locking/"
echo 'obj-y += proj63_route_probe.o proj63_mixed_fixture.o' >> "$s/kernel/locking/Makefile"
python3 - "$s" <<'PY'
from pathlib import Path
import sys
s=Path(sys.argv[1])
f=Path("tests/proj63/mixed-vm/fixture.c").read_text()
start=f.index("static bool enabled;")
end=f.index('__setup("proj63.mixed=", mixed_select);',start)+len('__setup("proj63.mixed=", mixed_select);')
f=f[:start]+"static int started;"+f[end:]
f=f.replace("#include <linux/init.h>", "#include <linux/init.h>\n#include <linux/moduleparam.h>")
f=f.replace("static int __init mixed_fixture(void)", "static int mixed_fixture(const char *v, const struct kernel_param *kp)")
f=f.replace("if (!enabled)\n\t\treturn 0;", 'if (!sysfs_streq(v, "1") || xchg(&started, 1))\n\t\treturn -EINVAL;')
f=f.replace("num_online_cpus() != 2","num_online_cpus() < 2")
f=f.replace("late_initcall(mixed_fixture);","static const struct kernel_param_ops ops = { .set = mixed_fixture };\nmodule_param_cb(run, &ops, NULL, 0200);")
(s/'kernel/locking/proj63_mixed_fixture.c').write_text(f)
PY
"$s/scripts/config" --file "$b/.config" -e PROJ63_MUTEX_PI -e DETECT_HUNG_TASK -e DETECT_HUNG_TASK_BLOCKER
make -s -C "$s" O="$b" olddefconfig
for sym in PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWLOCK_PI DETECT_HUNG_TASK_BLOCKER; do grep -qx "CONFIG_$sym=y" "$b/.config"; done
make -s -C "$s" O="$b" -j8 bzImage
sha256sum "$b/.config" "$b/arch/x86/boot/bzImage"
