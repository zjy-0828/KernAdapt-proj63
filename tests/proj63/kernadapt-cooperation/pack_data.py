#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Local evidence packaging only. Split large streams, preserve original files."""
import argparse
import json
import shutil
import tarfile
import tempfile
from pathlib import Path
from archive import sha, unpack
from receipt import require, read

CHUNK=40*1024*1024


def build(target,paths):
    require(not target.exists() and len({x.name for x in paths})==len(paths),'use a clean destination')
    target.mkdir(parents=True)
    table={}
    parts={}
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/'boots.tar.xz'
        with tarfile.open(p,'w:xz',preset=2,format=tarfile.PAX_FORMAT) as out:
            def scrub(h):
                require(h.isfile() or h.isdir(),'unexpected file type')
                h.uid=h.gid=h.mtime=0
                h.mode=0o755 if h.isdir() else 0o644
                h.uname=h.gname=''
                h.pax_headers={}
                return h
            for path in paths:
                require(not path.is_symlink() and path.exists(),'missing data')
                keys=[path] if path.is_file() else sorted(path.rglob('*'))
                for f in keys:
                    require(not f.is_symlink(),'evidence may not contain links')
                    if f.is_file():
                        table[f.relative_to(path.parent).as_posix()]=sha(f)
                out.add(path,arcname=path.name,filter=scrub)
        with p.open('rb') as src:
            while True:
                data=src.read(CHUNK)
                if not data:
                    break
                name='boots.tar.xz'+(f'.{len(parts):03d}' if p.stat().st_size>CHUNK else '')
                (target/name).write_bytes(data)
                parts[name]=sha(target/name)
        info=dict(roots=[f.name for f in paths],parts=parts,digest=sha(p),files=len(table),
                  tree=tree(table),size=p.stat().st_size)
    (target/'index.json').write_text(json.dumps(info,indent=2,sort_keys=True)+'\n')
    print(target,len(table),'files',info['size'],'packed bytes',len(parts),'parts')


def tree(table):
    from hashlib import sha256
    data=''.join(f'{table[k]}  {k}\n' for k in sorted(table))
    return sha256(data.encode('utf-8')).hexdigest()


def restore(source,parent):
    idx=read(source/'index.json')
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/'boots.tar.xz'
        with p.open('xb') as dest:
            for name,h in sorted(idx['parts'].items()):
                piece=source/name
                require(Path(name).name==name and sha(piece)==h,'damaged archive part')
                with piece.open('rb') as f:
                    shutil.copyfileobj(f,dest,1024*1024)
        require(p.stat().st_size==idx['size'] and sha(p)==idx['digest'],'whole archive checksum')
        unpack(p,parent)
    require(sorted(v.name for v in parent.iterdir())==sorted(idx['roots']),'extra or missing batch')
    table={p.relative_to(parent).as_posix():sha(p) for p in parent.rglob('*') if p.is_file()}
    require(len(table)==idx['files'] and tree(table)==idx['tree'],'file set or byte mismatch')
    print(source,len(table),'files verified')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('op',choices=['create','restore'])
    p.add_argument('archive',type=Path)
    p.add_argument('paths',type=Path,nargs='+')
    a=p.parse_args()
    if a.op=='create':
        build(a.archive,a.paths)
    else:
        require(len(a.paths)==1,'specify one new unpack directory')
        restore(a.archive,a.paths[0])
