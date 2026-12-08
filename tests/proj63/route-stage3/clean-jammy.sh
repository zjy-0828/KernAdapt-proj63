#!/usr/bin/env bash
# Fresh signed Ubuntu 22.04 amd64 package universe, with no installation.
set -euo pipefail
source_repo=$(realpath "${1:?path to committed repository to clone}")
run=$(realpath -m "${2:?new output directory}")
[[ ! -e "$run" ]]
mkdir -p "$run"/{home,tmp,apt/lists/partial,apt/archives/partial,apt/empty,apt/log,lab/qemu}
export HOME="$run/home" TMPDIR="$run/tmp" XDG_CACHE_HOME="$run/home/.cache"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null LC_ALL=C
unset LD_LIBRARY_PATH QEMU_MODULE_DIR QEMU_LAB
# Empty package status forces a complete dependency closure. No host apt cache is read.
touch "$run/apt/status"
echo 'deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://archive.ubuntu.com/ubuntu jammy main' > "$run/apt/sources.list"
cat >"$run/apt/config" <<EOF
Dir::Etc::main "/dev/null";
Dir::Etc::parts "$run/apt/empty";
Dir::Etc::sourcelist "$run/apt/sources.list";
Dir::Etc::sourceparts "$run/apt/empty";
Dir::Etc::preferences "/dev/null";
Dir::Etc::preferencesparts "$run/apt/empty";
Dir::State "$run/apt";
Dir::State::status "$run/apt/status";
Dir::State::lists "$run/apt/lists";
Dir::Cache "$run/apt";
Dir::Cache::archives "$run/apt/archives";
Dir::Log "$run/apt/log";
APT::Architecture "amd64";
APT::Architectures {"amd64";};
APT::Install-Recommends "false";
Acquire::Languages "none";
Acquire::Retries "3";
EOF
export APT_CONFIG="$run/apt/config"
apt-get update >"$run/update.log" 2>&1
index=$(find "$run/apt/lists" -type f -name '*_InRelease' -print -quit)
gpgv --keyring /usr/share/keyrings/ubuntu-archive-keyring.gpg --status-fd 1 "$index" > "$run/signature.txt" 2>&1
python3 - "$run" >"$run/download.log" 2>&1 <<'PY'
"""Fetch APT's empty-status dependency closure and verify Releases -> Packages -> debs."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import re
import shlex
import subprocess
import sys
from urllib.parse import unquote, urlparse

out=Path(sys.argv[1])
archive=out/'apt/archives'
indices=out/'apt/lists'
signed,=indices.glob('*_InRelease')
index,=indices.glob('*_main_binary-amd64_Packages*')
data=subprocess.check_output(['/usr/lib/apt/apt-helper','cat-file',index])
checksum=hashlib.sha256(data).hexdigest()
section=signed.read_text().split('\nSHA256:\n',1)[1].split('\nSHA512:',1)[0]
if not re.search(r'^ '+checksum+r'\s+'+str(len(data))+r' main/binary-amd64/Packages$',section,re.M):
    raise ValueError('wrong signed Packages digest')
records={}
for para in data.decode().strip().split('\n\n'):
    row=dict(line.split(': ',1) for line in para.splitlines() if not line.startswith(' ') and ': ' in line)
    if 'Filename' in row: records[row['Filename']]=row
plan_path=out/'download-plan.txt'
plan=plan_path.read_text() if plan_path.exists() else subprocess.check_output(['apt-get','--print-uris','--yes','install','qemu-system-x86','qemu-system-data','seabios'],text=True)
(out/'download-plan.txt').write_text(plan)
jobs=[]
for line in plan.splitlines():
    if not line.startswith("'https://"):continue
    url,name,size,_=shlex.split(line)
    key=unquote(urlparse(url).path).split('/ubuntu/',1)[1]
    record=records[key]
    if int(record['Size'])!=int(size) or Path(name).name!=name:raise ValueError(key)
    jobs.append((name,key,record))

def download(job):
    name,key,r=job
    destination=archive/name
    if destination.is_file() and hashlib.sha256(destination.read_bytes()).hexdigest()==r['SHA256']:
        return '\t'.join([r['Package'],r['Version'],r['Architecture'],r['SHA256'],'verified-local-download: '+key])
    origins=('https://archive.ubuntu.com/ubuntu/','https://mirrors.tuna.tsinghua.edu.cn/ubuntu/','https://mirrors.edge.kernel.org/ubuntu/','https://mirrors.mit.edu/ubuntu/')
    for origin in origins*2:
        result=subprocess.run(['curl','--fail','--silent','--show-error','--location','--connect-timeout','10','--max-time','100','--retry','2','--retry-all-errors','--output',destination,origin+key])
        if result.returncode==0 and hashlib.sha256(destination.read_bytes()).hexdigest()==r['SHA256']:
            return '\t'.join([r['Package'],r['Version'],r['Architecture'],r['SHA256'],origin+key])
    raise ValueError('download or digest failed '+name)
with ThreadPoolExecutor(max_workers=10) as pool:
    lines=list(pool.map(download,jobs))
if not lines:raise ValueError('empty dependency plan')
(out/'downloads.tsv').write_text('\n'.join(lines)+'\n')
(out/'index.sha256').write_text(checksum+'  main/binary-amd64/Packages\n')
PY
for deb in "$run"/apt/archives/*.deb; do
    dpkg-deb -f "$deb" Package Version Architecture | tr '\n' ' '
    sha256sum "$deb" | cut -d' ' -f1
    dpkg-deb -x "$deb" "$run/lab/qemu"
done >"$run/packages.txt"
# Invoke the downloaded executable with its own loader and both Debian library dirs.
# No host ld.so.cache entries are used for the VM process.
prefix="$run/lab/qemu"
triplet=x86_64-linux-gnu
loader="$prefix/lib/$triplet/ld-linux-x86-64.so.2"
test -x "$loader"
mv "$prefix/usr/bin/qemu-system-x86_64" "$prefix/usr/bin/qemu-system-x86_64.real"
cat >"$prefix/usr/bin/qemu-system-x86_64" <<EOF
#!/bin/sh
exec "$loader" --inhibit-cache --library-path "$prefix/lib/$triplet:$prefix/usr/lib/$triplet" "$prefix/usr/bin/qemu-system-x86_64.real" "\$@"
EOF
chmod +x "$prefix/usr/bin/qemu-system-x86_64"
"$loader" --inhibit-cache --library-path "$prefix/lib/$triplet:$prefix/usr/lib/$triplet" --list "$prefix/usr/bin/qemu-system-x86_64.real" >"$run/qemu-ld.txt"
git clone --no-local --single-branch --no-tags "$source_repo" "$run/repo" >"$run/clone.log" 2>&1
cd "$run/repo"
git rev-parse HEAD >"$run/revision.txt"
export QEMU_LAB="$run/lab"
export PROJ63_DEMO_CPUS="${PROJ63_DEMO_CPUS:-$(python3 -c 'import os; print(",".join(map(str, sorted(os.sched_getaffinity(0))[:6])))')}"
# Remove any host-installed QEMU from PATH while retaining ordinary host build tools.
if command -v qemu-system-x86_64 >/dev/null; then
    mkdir "$run/toolpath"
    for name in bash dirname python3 sha256sum realpath cp cmp tar gzip mkdir date mktemp ln make taskset env; do
        ln -s "$(command -v "$name")" "$run/toolpath/$name"
    done
    export PATH="$run/toolpath"
fi
make replay-proj63-rwsem >"$run/replay.log" 2>&1
make demo-proj63-rwsem >"$run/live.log" 2>&1
cat "$run/replay.log" "$run/live.log"
