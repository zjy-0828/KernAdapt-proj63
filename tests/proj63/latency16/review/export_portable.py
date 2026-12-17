"""Extract selected 57Q fields and byte-preserving serial logs. Run from repository root."""
import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import struct
from contextlib import contextmanager
from pathlib import Path

ROOT = Path.cwd()
RAW = ROOT / 'results/dec16'
EV = ROOT / 'evidence/proj63/2026-12-16-latency'
INDEX = EV / 'acceptance/six/six-boots.csv'
HEADER = 'study,stage,boot,id,loops,seq,warmup,attempt,got,wait_ns,hpid,hcpu,aftercpu,obj,lpid0,lobj0,lpid1,lobj1,xpid,xobj,xtry,xgot,l0_end,l1_end'
REC = struct.Struct('<57Q')
CASES = {'stress': ('NPF', (1,2,11,12), 4800000),
         'extra': ('NPF', (3,), 1600000),
         'backend': ('NPL', (18,), 1600000)}


def require(ok, context):
    if not ok:
        raise ValueError(context)


def checked_input(relative, hashes):
    data = (RAW / relative).read_bytes()
    require(hashlib.sha256(data).hexdigest() == hashes[str(relative)], relative)
    return data


@contextmanager
def compressed(path):
    with path.open('xb') as raw:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=4, mtime=0) as stream:
            with io.TextIOWrapper(stream, encoding='utf-8', newline='') as text:
                yield text


def selections():
    with INDEX.open(newline='') as f:
        rows = iter(csv.DictReader(f))
        for study, (arms, ids, loops) in CASES.items():
            folder = EV / study
            hashes = {}
            for line in (folder / 'raw.sha256').read_text().splitlines():
                digest, key = line.split()
                require(key not in hashes, key)
                hashes[key] = digest
            for stage, suffix, blocks in [('screen', '-check', 2), ('run', '12', 12)]:
                plan = json.loads((folder / (stage+'-plan.json')).read_bytes())
                require(len(plan['order']) == blocks, (study, stage))
                cfg = {k:int(v,0) for k,v in re.findall(r'p63\.(\w+)=(\S+)', plan['params'])}
                require((cfg['n'],cfg['warm'],cfg['long']) == (1024,256,loops), cfg)
                layout = []
                end = 0
                for i in range(32):
                    if not cfg['mask'] & (1<<i):
                        continue
                    for work in ([0] if i in (0,5,13,21) else [cfg['short'],cfg['long']]):
                        end += cfg['warm'] + (cfg['n'] if work else cfg['u'])
                        layout.append((i,work,end))
                for block, order in enumerate(plan['order'],1):
                    require(sorted(order) == sorted(plan['images']), order)
                    for arm in order:
                        if arm not in arms:
                            continue
                        boot = f'{block:02}-{arm}'
                        for i in ids:
                            r = next(rows, None)
                            require(r and (r['study'],r['stage'],r['boot'],r['arm'],int(r['id']),int(r['loops'])) ==
                                    (study,stage,boot,arm,i,loops), (study,stage,boot,i,r))
                        yield study, stage, boot, Path(study+suffix)/boot, hashes, layout
        require(next(rows,None) is None, 'unexpected trailing index rows')


def write_request(writer, buf, end, study, stage, boot, i, work, seq, d):
    x = REC.unpack_from(buf, (end-1280+seq)*REC.size)
    require(x[:3] == (i,work,seq) and 0 < x[3] < x[4], (d,i,seq))
    writer.writerow((study,stage,boot,i,work,seq,int(seq<256),x[3],x[4],x[4]-x[3],
                     x[5],x[6],x[38],x[7],x[40],x[42],x[41],x[43],
                     x[50],x[51],x[24],x[25],x[10],x[18]))


def export(out):
    out.mkdir(parents=True, exist_ok=False)
    files = [out/'requests.csv.gz', out/'serial.jsonl.gz']
    boots = cells = total = 0
    with compressed(files[0]) as req, compressed(files[1]) as logs:
        req.write(HEADER+'\n')
        writer = csv.writer(req, lineterminator='\n')
        for study,stage,boot,d,hashes,layout in selections():
            log = checked_input(d/'serial.log',hashes).decode('utf-8')
            buf = checked_input(d/'rows.bin',hashes)
            done = [tuple(map(int,x)) for x in re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)',log)]
            require(done == layout and len(buf) == layout[-1][2]*REC.size,d)
            logs.write(json.dumps(dict(study=study,stage=stage,boot=boot,serial=log),
                                  ensure_ascii=False,separators=(',',':'))+'\n')
            boots += 1
            _,ids,loops = CASES[study]
            extracted = []
            for i,work,end in layout:
                if i not in ids or work != loops:
                    continue
                extracted.append(i)
                cells += 1
                for seq in range(1280):
                    write_request(writer, buf, end, study, stage, boot, i, work, seq, d)
                    total += 1
            require(tuple(extracted) == ids, d)
            del buf
    require((boots,cells,total)==(126,252,322560), (boots,cells,total))
    with gzip.open(files[0],'rt',encoding='utf-8') as f:
        require(next(f).rstrip('\n')==HEADER,HEADER)
        first = next(f).rstrip('\n')
        require(1+sum(1 for _ in f)==total, 'request count')
    with gzip.open(files[1],'rt',encoding='utf-8') as f:
        for line,sel in zip(f,selections(),strict=True):
            entry = json.loads(line)
            study,stage,boot,d,hashes,_ = sel
            require((entry['study'],entry['stage'],entry['boot'])==(study,stage,boot),d)
            require(hashlib.sha256(entry['serial'].encode('utf-8')).hexdigest()==hashes[str(d/'serial.log')],d)
    with (out/'SHA256SUMS').open('x',encoding='ascii',newline='') as f:
        for path in files:
            f.write(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n')
            print(path,path.stat().st_size)
    print(boots,cells,total,first)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    export(parser.parse_args().output)
