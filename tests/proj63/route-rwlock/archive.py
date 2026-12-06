"""Package local cold boots without duplicating identical frozen kernel/PID1 bytes."""
import argparse,gzip,hashlib,json,os,shutil
from pathlib import Path
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def put(source,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists():assert sha(dest)==sha(source)
    else:shutil.copyfile(source,dest)
def pack(run,e,name):
    m=json.loads((run/'freeze.json').read_text());d=e/name;d.mkdir(parents=True,exist_ok=False)
    for n in ('freeze.json','freeze.sha256'):shutil.copyfile(run/n,d/n)
    for n,h in m['inputs'].items():
        assert sha(run/'inputs'/n)==h
        put(run/'inputs'/n,e/'objects'/h)
    for r in m['plan']:
        b=run/r['stem'];dest=d/r['stem'];dest.mkdir()
        shutil.copyfile(b/'boot.json',dest/'boot.json')
        raw=(b/'serial.txt').read_bytes();(dest/'serial.txt.gz').write_bytes(gzip.compress(raw,compresslevel=6,mtime=0))
def restore(e,out,name):
    d=e/name;m=json.loads((d/'freeze.json').read_text());out.mkdir(parents=True,exist_ok=False)
    for n in ('freeze.json','freeze.sha256'):shutil.copyfile(d/n,out/n)
    for n,h in m['inputs'].items():
        src=e/'objects'/h;assert sha(src)==h;dest=out/'inputs'/n;dest.parent.mkdir(parents=True,exist_ok=True)
        try:os.link(src,dest)
        except OSError:shutil.copyfile(src,dest)
    for r in m['plan']:
        b=d/r['stem'];dest=out/r['stem'];dest.mkdir()
        for n in ('boot.json','serial.txt.gz'):shutil.copyfile(b/n,dest/n)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('direction',choices=['pack','restore']);p.add_argument('run',type=Path);p.add_argument('evidence',type=Path);p.add_argument('name');a=p.parse_args()
    if a.direction=='pack':pack(a.run,a.evidence,a.name)
    else:restore(a.evidence,a.run,a.name)
