#!/bin/bash
# SPDX-License-Identifier: MIT
# AI-assisted, disposable mounted UDF object test. Never install on a host.
set -euo pipefail
: "${KA_LAB:?}" "${S:?}" "${T:?}"
flock -xn 9
dest=$S/$1
mkdir "$dest"
cd "$S/repo"
git rev-parse HEAD > "$dest/revision"
# Generate an isolated additive diagnostic, leaving udf-diag.patch unchanged.
python3 -B - "$T" "$dest" <<'PY'
from pathlib import Path
import sys
t, d = (Path(x) for x in sys.argv[1:])
p = (t/"udf-diag.patch").read_text()
pos = p.index("diff --git a/fs/udf/ka_diag.c")
header, body = p[:pos], p[pos:]
prefix, rows = body.split("@@ -0,0 +1,",1)
count, rows = rows.split(" @@\n",1)
assert len(rows.splitlines()) == int(count)
def added(file):
    return "".join("+" + line + "\n" for line in (t/file).read_text().splitlines())
extra = added("udf-ops.c")
rows = rows.replace("+long ka12_control(", extra + "+\n+long ka12_control(")
rows = rows.replace("+\tret = command(sb, op);", "+\tret = op == 90 ? ka_ops_test(sbi) : command(sb, op);")
assert "ka_ops_test(sbi)" in rows and "ka_ops_spawn" in rows
name = "include/linux/proj63_thread_rwlock_reader_ops.h"
ops = added("ops.h")
new = f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n@@ -0,0 +1,{len(ops.splitlines())} @@\n" + ops
(d/"supplement.patch").write_text(header + prefix + f"@@ -0,0 +1,{len(rows.splitlines())} @@\n" + rows + new)
init = (t/"udf-init.c").read_text()
assert init.count("\tattach(A);")==1
init = init.replace("\tattach(A);", """\tattach(A);
	REQ(!ctl(80));
	REQ(!ctl(90));
	REQ(!ctl(80));
	detach();
	printf("KA_MORE_PASS id=%s\\n", boot_id);
	stop();""")
(d/"ops-init.c").write_text(init)
PY
gcc -static -pthread -O2 -Wall -Wextra -Werror "$dest/ops-init.c" -o "$dest/init"
for arm in reader:11111 spin:11100; do
  name=${arm%:*}
  KA_UDF="$name" KA_UDF_DIAG=ops KA_DIAG_PATCH="$dest/supplement.patch" KA_RUN="$dest/$name" bash "$T/stage.sh" "${arm#*:}" 11
  test ! -f "$KA_LAB/linux/include/linux/proj63_thread_rwlock_reader_ops.h"
  test ! -f "$KA_LAB/linux/fs/udf/ka_diag.c"
done
cd "$dest"
cat > list <<EOF
dir /dev 755 0 0
nod /dev/console 600 0 0 c 5 1
file /init $dest/init 755 0 0
EOF
reader/obj/usr/gen_init_cpio list > ops.cpio
sha256sum ops.cpio init ops-init.c supplement.patch "$T"/{ops.h,udf-ops.c,ops.py,ops-build.sh} > inputs.sha256
