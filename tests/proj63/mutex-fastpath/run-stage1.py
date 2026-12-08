"""Run and verify the frozen 12-boot stage-1 matrix with typed slowpath scope."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

p = argparse.ArgumentParser(description=__doc__)
for arg in ('native', 'pi', 'initrd', 'elf', 'qemu-lab', 'out'):
    p.add_argument('--' + arg, required=True, type=Path)
a = p.parse_args()
tests = Path(__file__).resolve().parents[1]
stage = tests / 'route-stage1'
sys.path.insert(0, str(stage))
from audit import loader_text, replay
a.out.mkdir()
order = [('native','off'), ('pi','off'), ('native','on'), ('pi','on'),
         ('native','trace'), ('pi','trace')]
plans = [dict(stem=f'{i:02d}-{arm}-{mode}', arm=arm, mode=mode)
         for i,(arm,mode) in enumerate(order + order[::-1], 1)]
freeze = dict(images={arm:digest(getattr(a,arm)) for arm in ('native','pi')},
              repetitions=2, plans=plans, initrd_sha=digest(a.initrd),
              elf_sha=digest(a.elf), interruptible='tracing', pressure=True, retry=True)
manifest = a.out / 'freeze.json'
manifest.write_text(json.dumps(freeze, indent=2) + '\n')
(a.out / 'freeze.sha256').write_text(digest(manifest) + '\n')
for plan in plans:
    arm,mode = plan['arm'],plan['mode']
    dest = a.out / plan['stem']
    subprocess.run([sys.executable, str(stage/'boot.py'), '--qemu-tools', str(tests/'mutex-vm'),
                    '--qemu-lab', str(a.qemu_lab), '--kernel', str(getattr(a,arm)),
                    '--initrd', str(a.initrd), '--mode', mode, '--out', str(dest)], check=True)
# The original strict audit checks the kernel witnesses and all event ordering.
replay(a.out, a.out/'derived')
for plan in plans:
    if plan['mode'] == 'off':
        continue
    text = loader_text(a.out / plan['stem'] / 'serial.txt')
    target = '__mutex_lock_slowpath' if plan['arm'] == 'native' else 'proj63_mutex_lock_slowpath'
    assert text.count(f'MUTEX_ORDINARY_TARGET symbol={target} slow_only=1') == 1
    assert text.count('MUTEX_ORDINARY_LINK hook=') == 3
