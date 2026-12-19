#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Standalone static tests. All synthetic records are throwaway and never measured."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
S=HERE.parents[1]
sys.path.insert(0,str(HERE))
import compose

def ck(value,label):
    if not value:
        raise ValueError(label)


def test():
    checks=[]
    with TemporaryDirectory(dir=HERE,prefix='unit-') as tmp:
        base=Path(tmp)
        src=base/'src'
        compose.generate(src)
        for sh in ('stage.sh','build.sh'):
            subprocess.run(['bash','-n',src/sh],check=True)
        subprocess.run(['sha256sum','--quiet','-c','sources.sha256'],check=True,cwd=src)
        checks.append('generated files and shell syntax')
        tree=base/'tree'
        (tree/'fs/udf').mkdir(parents=True)
        (tree/'include/linux').mkdir(parents=True)
        names=['fs/udf/'+n for n in ('Makefile','file.c','inode.c','super.c','udf_sb.h')]
        for name in names:
            shutil.copyfile(S/'candidate/linux'/name,tree/name)
        def files():
            return {str(path.relative_to(tree)):path.read_bytes() for path in tree.rglob('*') if path.is_file()}
        initial=files()
        def patch(mode):
            r=subprocess.run(['patch','--fuzz=0','--batch','-p1',mode],cwd=tree,
                             input=(src/'supplement.patch').read_bytes(),stdout=subprocess.PIPE,check=True)
            ck(b'offset' not in r.stdout,'offset')
        patch('--forward')
        ck((tree/'include/linux/proj63_thread_rwlock_reader_ops.h').read_bytes()==(src/'original/ops.h').read_bytes(),'ops.h')
        ck((src/'udf-ops.c').read_text() in (tree/'fs/udf/ka_diag.c').read_text(),'ops source')
        patch('--reverse')
        ck(initial==files(),'source restoration')
        checks.append('five UDF files, exact forward/reverse, no residue')
        sys.path.insert(0,str(src))
        import drive
        ck(drive.S==S and drive.MEDIA==S/'results/stage3.udf','root resolution')
        for arm in drive.ARMS:
            old=next((HERE.parent/'smoke03'/arm).glob('*/serial.log')).read_text()
            stat=drive.records(old)['STAT'][0]
            k=stat['k']
            lines=[]
            for i in (0,1):
                if arm=='reader':
                    kind,addr,owner,top,prio=('gate' if i else 'guard'),stat['gate' if i else 'g0'],10,20,19
                else:
                    kind,addr,owner,top,prio='retry',k,0,0,89
                lines.append(f'KA_OPS lock={k} write={i} holder=10 waiter=20 prio=89,{prio},89 rc=-4 ns=10 retry=1 clean=1 '
                             f'kind={kind} target={addr} owner={owner} top={top} high=19,19 blocked=0 '
                             f'tries={0 if i else -1},0,0,1,1 kill_ok=0 observed={100*i+1} signal={100*i+2}\n')
            lines.append(f'KA_OPS_STAT arm={arm} k={k} reads=1 writes=0 clean=1 debug=1\n')
            raw=old.replace('KA12_PAIR i=1',''.join(lines)+'KA12_PAIR i=1',1)
            raw=raw.replace('KA_GUEST_DONE','KA_KMSG records=3 bytes=200 warnings=0\nKA_GUEST_DONE')
            ck(len(drive.extra(raw,arm,k))==2,'synthetic flow')
            checks.append(arm+' synthetic integrated parser')
            for a,b in [('rc=-4','rc=0'),('blocked=0','blocked=1'),('debug=1','debug=0'),
                        ('kill_ok=0','kill_ok=-4'),('tries=-1,0','tries=-1,1'),('target=','target=0'),
                        ('KA_OPS lock=','KA_OPS lock=0'),('signal=2','signal=0')]:
                try:
                    drive.extra(raw.replace(a,b,1),arm,k)
                except ValueError:
                    checks.append(arm+' reject '+a)
                else:
                    raise RuntimeError('false accept '+a)
        fake=base/'unit'
        fake.mkdir()
        for level,warns in ((6,0),(4,1),(3,1)):
            buf=(f'6,0,100,-;Linux version 6.18.0 testing\n{level},1,102,-;arbitrary message\n'
                 '12,2,104,-;KA_UDF_PASS id=unit unmounts=2\n').encode()
            (fake/'kmsg.raw').write_bytes(buf)
            (fake/'serial.log').write_text(f'KA_KMSG records=3 bytes={len(buf)} warnings={warns}\n')
            result=drive.logging_report(fake)
            ck(not result['errors'] and not result['other_user_alerts'] and
               len(result['kernel_warnings'])==warns,'priority handling')
            checks.append('raw priority '+str(level))
        (fake/'kmsg.raw').write_bytes(buf.replace(b',1,102,',b',8,102,'))
        ck(drive.logging_report(fake)['errors'],'sequence')
        checks.append('log gap')
        print(json.dumps(dict(kind='STATIC ONLY, NO BUILD OR BOOTS', checks=checks,
              hashes={n:hashlib.sha256((HERE/n).read_bytes()).hexdigest()
                      for n in ('compose.py','build.sh','drive.py','static_check.py')}),indent=2))


if __name__=='__main__':
    test()
