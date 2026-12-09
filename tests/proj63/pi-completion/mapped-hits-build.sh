#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
repo=$(git -C "$p" rev-parse --show-toplevel)
d=${1:?fresh build path}; safe=${2:?cancellation-safe source}
mkdir "$d/source"
src=src/lockcoop/src/sched_ext
git -C "$repo" archive 2bb29b3 "$src" | tar xf - -C "$d/source"
python3 - "$d/source/$src/scx_lockcoop.bpf.c" "$safe" "$d/fixture.c" <<'PY'
from pathlib import Path
import sys
bp,base,out=map(Path,sys.argv[1:])
s=bp.read_text()
needle='\t__type(value, u64);\n} lc_help_stats'
assert s.count(needle)==1
bp.write_text(s.replace(needle,'\t__uint(map_flags, BPF_F_MMAPABLE);\n'+needle))
s=base.read_text().replace('#include <errno.h>','#include <errno.h>\n#include <sys/mman.h>')
s=s.replace('static u64 hits(int fd)','static const u64 *mapped_hits;\nstatic u64 syscall_hits(int fd)')
needle='#include "fixture-v2.h"'
s=s.replace(needle,'''static u64 hits(int fd)
{
    return mapped_hits ? __atomic_load_n(mapped_hits,__ATOMIC_ACQUIRE) : syscall_hits(fd);
}
'''+needle)
needle='    pthread_mutexattr_t attr;'
s=s.replace(needle,'''    if(getenv("PC_MAPPED_HITS")) {
        CHECK(stats>=0);
        mapped_hits=mmap(NULL,sysconf(_SC_PAGESIZE),PROT_READ,MAP_SHARED,stats,0);
        CHECK(mapped_hits!=MAP_FAILED && hits(stats)==syscall_hits(stats));
    }
    printf("MAPPED_HITS enabled=%d\\n",mapped_hits!=NULL);
'''+needle)
s=s.replace("    CHECK(!close(page_fd));",'''    if(mapped_hits) {
        CHECK(hits(stats)==syscall_hits(stats));
        CHECK(!munmap((void *)mapped_hits,sysconf(_SC_PAGESIZE)));
    }
    CHECK(!close(page_fd));''')
out.write_text(s)
PY
gcc -O2 -static -pthread -I"$p" "$d/fixture.c" -o "$d/fixture"
bash "$repo/tests/proj63/route-stage1/build-tool.sh" "$d/source" /home/zhoujingyi/wsl-sched-ext-6.18.58.1/source/tools/sched_ext "$d/tool"
