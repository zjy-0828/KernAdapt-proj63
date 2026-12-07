"""Run fixed cold boots using the Phase 3 lab binaries. Each result is immutable."""
import csv, hashlib, json, os, re, resource, statistics, subprocess, sys, time
from pathlib import Path
from math import exp, log
repo=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(repo/'tests/proj63/mutex-vm'))
from run import qemu_command

profiles=['ref','budget','threshold','cooldown']
orders=[['plain','coop','both','pi'],['coop','pi','plain','both'],
        ['pi','both','coop','plain'],['both','plain','pi','coop']]
windows=['solo','short0','short2','long0','long2']
def dump(path,data):
    with path.open('x') as f: json.dump(data,f,indent=2); f.write('\n')
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def points(text):
    out={}
    for window in windows:
        body=text.split('P4_BEGIN '+window+'\n')[1].split('P4_END '+window)[0]
        vals=dict(re.findall(r'^([^:\n]+?)\s*:\s*([^\n]+)$',body,re.M))
        vals={k.strip():v.strip() for k,v in vals.items()}
        if int(vals['Threads'])!=(1 if window=='solo' else 8) or int(vals['Hog threads'])!=(2 if window.endswith('2') else 0) or int(vals['Critical section'].split()[0])!=(200 if window.startswith('long') else 20):
            raise ValueError('workload '+window)
        ticks=[[int(v) for v in line.split()[1:9]] for line in body.splitlines() if line.startswith('cpu ')]
        if len(ticks)!=2: raise ValueError('CPU sampling')
        delta=[b-a for a,b in zip(*ticks)]
        if sum(delta)<=0: raise ValueError('elapsed ticks')
        out[window]={'tps':float(vals['Throughput'].split()[0]),'ops':int(vals['Total ops']),
            'p99':int(vals['Lock wait p99'].split()[0]),'p999':int(vals['Lock wait p99.9'].split()[0]),
            'max_us':float(vals['Lock wait max'].split()[0]),'zero':int(vals['Zero-progress thr']),
            'jain':float(vals['Jain fairness']),'min_ops':int(vals['Ops/thread min']),
            'guest_cpu_pct':100*(sum(delta)-delta[3]-delta[4])/sum(delta)}
    return out
def choose(data):
    # Two independent screen blocks. A candidate must earn its place in both.
    scores={}
    for name in profiles[1:]:
        gains=[]
        for block in [1,2]:
            base=data[f'screen-{block}-both-ref']
            trial=data[f'screen-{block}-both-{name}']
            gain=exp(statistics.mean(log(trial[w]['tps']/base[w]['tps']) for w in windows[1:]))
            if gain<1.05 or any(trial[w]['zero'] or trial[w]['p99']>base[w]['p99']*1.10 for w in windows):
                break
            gains.append(gain)
        if len(gains)==2:scores[name]=min(gains)
    return max(scores,key=scores.get) if scores else 'ref'

if __name__=='__main__':
    d=Path(sys.argv[1]).resolve();base=Path(sys.argv[2]).resolve();lab=base.parent
    cpio=d/'root.cpio';elf=base/'fast-tool/scx_lockcoop'
    assert sha(elf)=='a1dd7eef3c3ccd5ad53e22ca0a1892391dafca5cb961f6d98343f8b5fbf4c9af'
    images={a:base/'kernels'/('build-pi' if a in ['pi','both'] else 'build-native')/'arch/x86/boot/bzImage' for a in orders[0]}
    plan=[('screen',b,'both',k) for b,order in enumerate((profiles,profiles[::-1]),1) for k in order]
    plan += [('baseline',b,a,'ref') for b,order in enumerate(orders,1) for a in order]
    plan += [('holdout',1,a,'selected' if a in ['coop','both'] else 'ref') for a in orders[-1]]
    q,env,version=qemu_command(lab,'tcg')
    q[q.index('-smp')+1]='4,sockets=1,cores=4,threads=1';q[q.index('-m')+1]='1536M'
    dump(d/'freeze.json',dict(plan=plan,images={a:sha(p) for a,p in images.items()},cpio=sha(cpio),elf=sha(elf),driver=sha(Path(__file__)),qemu=version,mask='12,14,16,18'))
    data={};failures=[]
    for phase,b,a,k in plan:
        if phase=='holdout' and not (d/'selected.json').exists():
            selected=choose(data) if all(f'screen-{i}-both-{p}' in data for i in [1,2] for p in profiles) else 'ref'
            dump(d/'selected.json',dict(selected=selected,screen_complete=not any(n.startswith('screen') for n in failures)))
        if k=='selected':k=selected
        name=f'{phase}-{b}-{a}-{k}';cmd=['taskset','-c','12,14,16,18',*q,'-kernel',str(images[a]),'-initrd',str(cpio),'-append',f'console=ttyS0,115200 rdinit=/init panic=1 oops=panic loglevel=7 nokaslr clocksource=hpet route.arm={a} route.profile=futex route.id={name} route.knob={k}']
        serial=d/(name+'.serial.txt')
        t=time.monotonic();ru=resource.getrusage(resource.RUSAGE_CHILDREN)
        with serial.open('xb') as f:
            try: rc=subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=150).returncode
            except subprocess.TimeoutExpired: rc='timeout'
        usage=resource.getrusage(resource.RUSAGE_CHILDREN);text=serial.read_text(errors='replace');problem=''
        active='enabled' if a in ('coop','both') else 'disabled'
        try:
            if rc!=0 or f'ROUTE_DONE id={name} arm={a} active={active} final=disabled' not in text or 'reboot: Power down' not in text or re.search(r'Kernel panic|BUG:|Oops:|WARNING:.* at ',text):
                raise ValueError('boot lifecycle')
            data[name]=points(text)
        except (ValueError,IndexError,KeyError) as exc:
            failures.append(name);problem=str(exc)
        dump(d/(name+'.json'),dict(cmd=cmd,arm=a,block=b,knob=k,phase=phase,sha=sha(serial),rc=rc,problem=problem,wall=time.monotonic()-t,
            host_cpu_s=usage.ru_utime+usage.ru_stime-ru.ru_utime-ru.ru_stime,windows=data.get(name,{})))
        print(name,problem or 'PASS',flush=True)
    dump(d/'status.json',dict(planned=len(plan),passed=len(data),failures=failures))
