#!/usr/bin/env python3
"""Freeze simple driver inputs, then use the existing stage-one runner and replay."""
from argparse import ArgumentParser
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
import hashlib
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
STAGE1 = HERE.parent / 'route-stage1'
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--pressure', action='store_true', help='require source-bearing tick records')
    parser.add_argument('--retry', action='store_true', help='expect the same-TID retry fixture')
    parser.add_argument('output', type=Path)
    parser.add_argument('kernels', type=Path)
    parser.add_argument('initrd', type=Path)
    parser.add_argument('tool', type=Path)
    parser.add_argument('qemu_lab', type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(exist_ok=False, parents=True)
    arms = ('native', 'pi')
    images = {arm: args.kernels / ('build-'+arm) / 'arch/x86/boot/bzImage' for arm in arms}
    configs = [(args.kernels / ('build-'+arm) / '.config').read_text().splitlines() for arm in arms]
    if set(configs[0])-set(configs[1])!={'# CONFIG_PROJ63_MUTEX_PI is not set'} or set(configs[1])-set(configs[0])!={'CONFIG_PROJ63_MUTEX_PI=y'}:
        raise ValueError('expected only CONFIG_PROJ63_MUTEX_PI to differ')
    modes = ('off','on','trace')
    first = list(product(modes, arms))
    plan = [{'stem':f'{i:02d}-{a}-{m}', 'arm':a, 'mode':m} for i,(m,a) in enumerate(first+list(reversed(first)),1)]
    freeze = {'images':{a:digest(p) for a,p in images.items()},'repetitions':2,'plans':plan,
              'initrd_sha':digest(args.initrd),'elf_sha':digest(args.tool),'interruptible':'tracing',
              'utc':datetime.now(timezone.utc).isoformat()}
    if args.pressure:
        freeze['pressure'] = True
    if args.retry:
        freeze['retry'] = True
    path=out/'freeze.json';path.write_text(json.dumps(freeze,indent=2)+'\n')
    (out/'freeze.sha256').write_text(digest(path)+'\n')
    for boot in plan:
        a,m=boot['arm'],boot['mode']
        subprocess.run([sys.executable,str(STAGE1/'boot.py'),'--qemu-tools',str(HERE.parent/'mutex-vm'),
                        '--qemu-lab',str(args.qemu_lab),'--kernel',str(images[a]),'--initrd',str(args.initrd),
                        '--mode',m,'--out',str(out/boot['stem'])],check=True)
    subprocess.run([sys.executable,str(STAGE1/'audit.py'),str(out),str(out/'derived')],check=True)

if __name__=='__main__':
    main()
