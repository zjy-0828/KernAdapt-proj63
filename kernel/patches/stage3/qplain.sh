#!/bin/bash
# SPDX-License-Identifier: MIT
# Local image with no stage-three kernel fixtures or credential probes.
set -euo pipefail
: "$S" "$T"
[[ /proc/$$/fd/9 -ef "$HOME/.cache/kernadapt-proj63/host-heavy.lock" ]]
flock -xn 9
cd "$T/../../.."
d=$S/$1
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
python3 -IB kernel/patches/stage3/prepare.py --input review --output "$d"
bash kernel/patches/stage3/first4.sh "$d/linux"
sed "s/^.*  kernel\/locking\/rwsem.c$/$(cut -d' ' -f1 kernel/patches/stage3/first4.sha256)  kernel\/locking\/rwsem.c/" kernel/patches/stage3/review.sha256 > "$d/q.sha256"
git rev-parse HEAD > "$d/checkout"
git status --short > "$d/worktree"
o=$d/obj; tree=$d/linux
mkdir "$o"
cp "$T/debug.config" "$o/.config"
"$tree/scripts/config" --file "$o/.config" -e PROJ63_MUTEX_PI -e PROJ63_RWSEM_PI \
  -e PROJ63_RWSEM_READER_PI -e PROJ63_RWLOCK_PI -e PROJ63_RWLOCK_READER_PI \
  -e MULTIUSER -e BLOCK -e BLK_DEV -e UDF_FS -e PCI -e VIRTIO_MENU -e VIRTIO_PCI \
  -e VIRTIO_BLK -e DEVTMPFS -e PROC_FS -e TMPFS -e SHMEM -e PROJ63_UDF_CRED_RWLOCK \
  -e NET -d NETDEVICES -d SCHED_MC_PRIO -d X86_AMD_PSTATE
make -C "$tree" O="$o" olddefconfig
for x in MUTEX_PI RWSEM_PI RWSEM_READER_PI RWLOCK_PI RWLOCK_READER_PI UDF_CRED_RWLOCK; do
  grep -qx "CONFIG_PROJ63_$x=y" "$o/.config"
done
for x in NET PREEMPT LOCKDEP PROVE_LOCKING DEBUG_ATOMIC_SLEEP DEBUG_RT_MUTEXES DEBUG_RWSEMS IKCONFIG; do
  grep -qx "CONFIG_$x=y" "$o/.config"
done
if grep -E '^CONFIG_(PREEMPT_RT|PROJ63_.*VM_TEST|X86_AMD_PSTATE|NETDEVICES)=y' "$o/.config"; then exit 1; fi
make -C "$tree" O="$o" -j16 W=1 bzImage modules
cp "$o/arch/x86/boot/bzImage" "$o/.config" "$o/System.map" "$o/Module.symvers" "$d/"
cp "$tree/kernel/locking/"{Makefile,rwsem.c,rtmutex.c,rwbase_rt.c} "$d/"
(cd "$tree"; sha256sum -c "$d/q.sha256")
bash "$tree/scripts/extract-ikconfig" "$d/bzImage" > "$d/embedded.config"
cmp "$d/.config" "$d/embedded.config"
if grep -E 'ka3_|ka12_control|ka_diag|ka_ops_test|p63_.*fixture' "$d/System.map"; then exit 1; fi
for f in proj63_rwlock_direct_perf proj63_rwlock_typed_perf proj63_rwsem_fifo proj63_rwsem_fixture proj63_typed_function; do
  test ! -e "$o/kernel/locking/$f.o"
done
test -f "$o/fs/udf/inode.o"
test -f "$o/fs/udf/super.o"
# Generate PID 1 from the checked fixture, dropping diagnostic-only paths.
python3 -IB - "$T/udf-init.c" "$d/init.c" <<'PY'
from pathlib import Path
import sys
s = Path(sys.argv[1]).read_text()
def omit(start, end):
    global s
    i = s.index(start)
    s = s[:i] + s[s.index(end, i):]
omit("static int ctl(", "static void attach(")
omit("static void *worker(", "static atomic_int ready, running;")
omit("\tfor (i = 1; i <= 4; i++)","\tburst();")
s = s.replace("int main(void)\n{\n\tint i;", "int main(void)\n{")
s = s.replace('strstr(line, "udf.ka_diag=1") != NULL','strstr(line, "udf.ka_diag") == NULL')
s = s.replace("\tREQ(!ctl(80));\n","").replace("\tREQ(ctl(80) == 0);\n","")
s = s.replace("#define KA12_CTL 0xb75a\n","")
assert "KA12_CTL" not in s and "ctl(80)" not in s
Path(sys.argv[2]).write_text(s)
PY
cd "$d"
gcc -static -pthread -O2 -Wall -Wextra -Werror init.c -o init
printf 'dir /dev 755 0 0\nnod /dev/console 600 0 0 c 5 1\nfile /init %s/init 755 0 0\n' "$d" > list
"$o/usr/gen_init_cpio" list > plain.cpio
sha256sum bzImage .config System.map Module.symvers receipt.json Makefile *.c init plain.cpio > files.sha256
date -Is > built
python3 -IB - "$S" "$d" "$T/udf" <<'PY'
from pathlib import Path
import sys,re
s,d,launcher = map(Path,sys.argv[1:])
sys.path.insert(0,str(launcher))
from udfguest import boot,digest
media = s/"results/stage3.udf"
assert digest(media)=="537e737b1f5c1876d3c385a5044228834c48f0debbb6674515e752ce8641573c"
boot(d/"mount",d/"bzImage",d/"plain.cpio",4,"ka_udf_id="+d.name,
     ["KA_UDF_PASS id="+d.name+" unmounts=2","KA_GUEST_DONE","KA12_BURST","KA12_REJECT errno=22"],60,media)
raw=(d/"mount/serial.log").read_text()
a="111,222,644 d=111,222,755"
b="333,444,640 d=333,444,750"
assert re.findall(r"KA12_PAIR i=(\d) f=(.+)",raw)==[("1",a),("2",b),("3",b),("1",b)]
x=re.findall(r"KA12_BURST file=(\d+),(\d+) dir=(\d+),(\d+) mounts=32",raw)
assert len(x)==1 and sum(map(int,x[0][:2]))==sum(map(int,x[0][2:]))==248
assert not re.search(r"KA12_STAT|KA_OPS|KA12_BAD|KA_UDF_FAIL",raw)
print("plain mounted image OK",x)
PY
