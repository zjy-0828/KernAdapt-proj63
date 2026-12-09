"""Isolate the two generic futex syscall hooks using existing frozen loader profiles."""
from pathlib import Path
import os
import subprocess
import sys

p=Path(__file__).resolve().parent
root=Path(sys.argv[1]).resolve()
tools=root/"harness"
tools.mkdir()
code=(p/"boot.py").read_text().replace('arm in "09qrefgh"','arm in "09qrefghi"')
(tools/"boot.py").write_text(code)
s=(p/"init").read_text().replace('f) arm=K;', 'i) arm=K; export PC_OWNER_CHECKSUM=1;;\nf) arm=K;')
line='if test -n "$tool"; then'
assert s.count(line)==1
s=s.replace(line,'''if test "$physical_arm" = i; then
 opts="--sync-path-profile none --boost-profile short --stats-only --mutex-pi"
fi
'''+line)
(tools/"init").write_text(s)
args=sys.argv[2:]
env=dict(os.environ,PYTHONPATH=str(p.parent/"mutex-vm"))
subprocess.run([sys.executable,str(tools/"boot.py"),*args],env=env,check=True)
