"""Stage exact archived identities and boot with the existing 11-arm protocol."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / 'tests/proj63/mutex-vm'))
from run import sha

p = argparse.ArgumentParser()
p.add_argument('build', type=Path, help='O= output directory with .config and bzImage')
p.add_argument('out', type=Path, help='fresh directory')
p.add_argument('--initrd', type=Path, help='defaults to BUILD/initramfs.cpio')
p.add_argument('--lab', type=Path, help='directory with qemu/usr if QEMU is not installed')
a = p.parse_args()
ev = root / 'evidence/proj63/2026-12-12-mixed11'
subprocess.run(['sha256sum','--strict','--quiet','-c','SHA256SUMS'], cwd=ev, check=True)
img = json.loads((ev / 'run.json').read_text())['images']['11']
stage = a.out.resolve() / 'lab/build-11'
a.out.mkdir(parents=True, exist_ok=False)
(stage / 'arch/x86/boot').mkdir(parents=True)
if a.lab and (a.lab / 'qemu').is_dir():
    (stage.parent / 'qemu').symlink_to((a.lab / 'qemu').resolve(), target_is_directory=True)
sums = []
for key, name in [('kernel','arch/x86/boot/bzImage'), ('initrd','initramfs.cpio'), ('config','.config')]:
    path = a.initrd if key == 'initrd' and a.initrd else a.build / name
    if sha(path) != img[key+'_sha256']:
        sys.exit('not the verified Mixed 11 artifact: ' + str(path))
    shutil.copyfile(path, stage / name)
    sums.append(f'{sha(path)}  {name}\n')
(stage / 'image.sha256').write_text(''.join(sums))
(stage / 'proj63-source').write_text(img['source_id']+'\n')
print('Output:', a.out, flush=True)
subprocess.run([sys.executable,'-B',str(root / 'tests/proj63/mixed-vm/measurement.py'),
                '--lab',str(stage.parent),'--pairs','1','--arms','11','--out',str(a.out / 'measurement')],check=True)
