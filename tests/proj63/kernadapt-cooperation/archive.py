#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""No execution of archived files. Refuse absolute names, links, or collisions."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile
from receipt import read, require, check

SOURCE=Path(__file__).resolve().parents[3]/'evidence/proj63/2026-12-18-kernadapt-cooperation'
DEV=('continuity','diagnostic','environment','fixtures','guard-failure','pilots','queue',
     'reachable','reader-observe','reader-prototype')
REJECTIONS={'m02':'serial','m05':'serial','m06':'serial','ro1-09':'signal',
            'bg-1':'verifier','qa1/r8-left-C':'peer','pilotA/chain-K1':'snapshot'}


def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for buf in iter(lambda:f.read(1024*1024),b''):
            h.update(buf)
    return h.hexdigest()


def unpack(file,out):
    out.mkdir(parents=True,exist_ok=False)
    with tarfile.open(file,'r|*') as entries:
        for x in entries:
            p=PurePosixPath(x.name)
            require(not p.is_absolute() and '..' not in p.parts and '\\' not in x.name and
                    ':' not in x.name and (x.isfile() or x.isdir()),f'invalid entry {x.name}')
            path=out/p
            require(path.resolve().is_relative_to(out.resolve()),'untrusted path')
            if x.isdir():
                path.mkdir(parents=True,exist_ok=True)
                continue
            path.parent.mkdir(parents=True,exist_ok=True)
            with entries.extractfile(x) as src,path.open('xb') as dest:
                shutil.copyfileobj(src,dest,1024*1024)
            require(path.stat().st_size==x.size,'truncated entry')


def manifest(d,create=False):
    files=sorted(f for f in d.rglob('*') if f.is_file() and f!=d/'SHA256SUMS')
    require(all(not f.is_symlink() for f in files),'unexpected symlink')
    text=''.join(f'{sha(f)}  {f.relative_to(d).as_posix()}\n' for f in files)
    if create:
        (d/'SHA256SUMS').write_text(text)
    else:
        require((d/'SHA256SUMS').read_text()==text,'checksum or evidence file set changed')
    print('Bound',len(files),'files',sha(d/'SHA256SUMS'))


def verify_dev(d,reason):
    r=read(d/'result.json')
    require(r['files']=={p.name:sha(p) for p in d.iterdir() if p.name!='result.json' and p.is_file()},
            f'raw checksum {d}')
    text=(d/'serial.log').read_text()
    if reason=='serial':
        require(r['ok'] and 'KA_ONLINE pid=' in text and not re.search(
            '^KA_ONLINE pid=[0-9]+ state=enabled seq=1$',text,re.M),'expected interrupted serial')
    elif reason=='signal':
        require(not r['ok'] and 'Kernel panic' in text and 'KA_FAIL kernel/ka/readers.c:' in text
                and 's->h_rc ==' in text,'expected signal assertion')
    elif reason=='verifier':
        require(not r['ok'] and 'KA_FAIL stage=early-exit' in text and 'lockcoop_tick' in text
                and 'failed to load BPF skeleton' in text,'expected verifier rejection')
    elif reason=='snapshot':
        require(not r['ok'] and 'Kernel panic' in text and 'KA_FAIL kernel/ka/same_lock.c:' in text
                and '*pl == priority' in text,'expected snapshot assertion')
    elif reason=='peer':
        check(d)
        require('KA_CONFIG kind=8 ' in text and 'mask=2 ' in text and
                not re.search(r'KA_ACTOR role=M1 ',text) and
                re.search(r'KA_PEER .*epoch=7 .*cpu=2 .*action=2 ',text),
                'old unbound peer not captured')
    else:
        check(d)
    return r['files']['serial.log']


def development(output):
    ledger=[]
    rejected={}
    for section in DEV:
        for pack in sorted((SOURCE/section).glob('*.tar.xz')):
            with tempfile.TemporaryDirectory() as scratch:
                d=Path(scratch)/'raw'
                unpack(pack,d)
                for p in sorted(d.rglob('identity.json')):
                    name=p.parent.relative_to(d).as_posix()
                    reason=REJECTIONS.get(name)
                    serial=verify_dev(p.parent,reason)
                    if reason:
                        require(name not in rejected,'duplicate failure')
                        rejected[name]=reason
                    ledger.append(dict(archive=str(pack.relative_to(SOURCE)),name=name,
                                       serial=serial,rejection=reason,identity=sha(p),
                                       outcome=sha(p.parent/'result.json')))
    require(rejected==REJECTIONS and len(ledger)==310 and len({v['identity'] for v in ledger})==310,
            'development archive incomplete')
    print('Development only',len(ledger),'boots including',len(rejected),'rejected records')
    if output:
        output.write_text(json.dumps(ledger,indent=2,sort_keys=True)+'\n')
    return ledger


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('op',choices=['unpack','dev','check','index'])
    p.add_argument('path',type=Path,nargs='?')
    p.add_argument('destination',type=Path,nargs='?')
    a=p.parse_args()
    if a.op=='unpack':
        unpack(a.path,a.destination)
    elif a.op=='dev':
        development(a.path)
    else:
        manifest(a.path or SOURCE,a.op=='index')
