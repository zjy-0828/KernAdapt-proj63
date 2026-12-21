"""Write a NEW judge tree and provenance. Never edit or clean the source checkout."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import subprocess
import tarfile

BASE = '2f27f501065f380720a4fd149a6f105350f85783'

def ship(p):
    # Include the sources and original evidence referenced by the review
    # guides. Only assistant instructions and GitHub templates are local.
    return p != 'AGENTS.md' and not p.startswith('.github/')


def git(*args):
    return subprocess.check_output(['git', *args])

def tree(ref):
    files={}
    for row in git('ls-tree','-rz',ref).split(b'\0'):
        if not row:
            continue
        meta, name=row.split(b'\t',1)
        files[name.decode()]=meta.split()[-1].decode()
    return files

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path,help='new, empty destination outside the checkout')
    p=parser.parse_args()
    repo=Path(__file__).resolve().parents[2]
    os.chdir(repo)
    out=p.output.resolve()
    if repo==out or repo in out.parents:
        parser.error("use a new directory outside the repository")
    if git('status','--porcelain','--untracked-files=normal').strip():
        parser.error("commit or preserve changes before exporting HEAD")
    rev=git('rev-parse','HEAD').decode().strip()
    old=tree(BASE)
    new=tree(rev)
    items={k:v for k,v in new.items() if ship(k)}
    out.mkdir(parents=True,exist_ok=False)
    path=out/'KernAdapt-proj63'
    path.mkdir()
    (out/'revision.txt').write_text(rev+'\n')
    for file,paths in [('before.txt',old),('branch.txt',new),('review.txt',items)]:
        (out/file).write_text('\n'.join(sorted(paths))+'\n')
    with (out/'paths.tsv').open('w') as f:
        t=csv.writer(f,delimiter='\t',lineterminator='\n')
        t.writerow(['GitHub path','GitHub blob','branch path','branch blob','judge path','change'])
        for k in sorted(old.keys()|new.keys()):
            status='history' if k not in items else ('added' if k not in old else 'same' if old[k]==new[k] else 'changed')
            t.writerow([k if k in old else '',old.get(k,''),k if k in new else '',new.get(k,''),k if k in items else '',status])
    # Git archives retain mode bits. Resolve the evidence links only within the new tree.
    with subprocess.Popen(['git','archive','--format=tar',rev],stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout,mode='r|') as archive:
            for e in archive:
                if e.name not in items: continue
                q=path/e.name
                if not q.resolve().is_relative_to(path):
                    raise ValueError(e.name)
                q.parent.mkdir(parents=True,exist_ok=True)
                if e.issym():
                    if not (q.parent/e.linkname).resolve().is_relative_to(path):
                        raise ValueError(e.name)
                    q.symlink_to(e.linkname)
                    data=e.linkname.encode()
                elif e.isfile():
                    data=archive.extractfile(e).read()
                    with q.open('xb') as w: w.write(data)
                    q.chmod(e.mode & 0o755)
                else:
                    raise ValueError(e.name)
                blob=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
                if blob!=items[e.name]: raise ValueError('changed bytes '+e.name)
        if proc.wait(): raise SystemExit("git archive failed")
    for name in items:
        if not (path/name).is_file(): raise ValueError("missing "+name)
    print(rev,len(old),len(new),len(items),path)

if __name__ == "__main__":
    main()
