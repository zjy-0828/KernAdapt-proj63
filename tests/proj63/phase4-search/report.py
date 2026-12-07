"""Recompute the fixed experiment from raw serials and validate workload identity."""
import argparse
import csv
import json
import re
from pathlib import Path
from statistics import median

from experiment import choose, points, profiles, sha, windows


def write(path, rows):
    with path.open('x', newline='') as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def one(pattern, text):
    items = re.findall(pattern, text, re.M)
    if len(items) != 1:
        raise ValueError(f'{len(items)} matches for {pattern}')
    return items[0]


def kernel_rows(tag, text):
    lines = re.findall(r'\b'+tag+r' (\w+=.+)$', text, re.M)
    return [{k: int(v, 16 if k == 'lock' else 10)
             for k, v in (item.split('=') for item in line.split())} for line in lines]


def inspect(d, output):
    freeze = json.loads((d/'freeze.json').read_text())
    selected = json.loads((d/'selected.json').read_text())['selected']
    threshold = {'budget': 10, 'threshold': 2, 'cooldown': 1}
    data, boots, loads, raw_trials, rejected = {}, [], [], [], []
    seen = set()
    for phase, block, arm, knob in freeze['plan']:
        if knob == 'selected':
            knob = selected
        stem = f'{phase}-{block}-{arm}-{knob}'
        meta = json.loads((d/(stem+'.json')).read_text())
        serial = d/(stem+'.serial.txt')
        digest = sha(serial)
        assert digest == meta['sha'] and digest not in seen
        seen.add(digest)
        assert meta['cmd'][:3] == ['taskset','-c',freeze['mask']]
        if meta['problem']:
            rejected.append({'boot':stem,'problem':meta['problem']})
            continue
        text = serial.read_text()
        scx = arm in ('coop','both')
        pi = arm in ('pi','both')
        one('^ROUTE_BOOT id='+stem+' arm='+arm+' profile=futex state=disabled cpus=0-3 clock=hpet$',text)
        one('^ROUTE_DONE id='+stem+' arm='+arm+' active='+('enabled' if scx else 'disabled')+' final=disabled$',text)
        assert text.count('ROUTE_ATTACHED ops=lockcoop seq=1')==int(scx)
        assert text.count('P63ROUTE_DONE trials=8') == text.count('reboot: Power down') == 1
        assert not re.search(r'Kernel panic|Oops:|BUG:|WARNING:.* at ', text)
        grants=placements=budget_deny=rejects=cooldowns=0
        if scx:
            opts=one(r'^scx_lockcoop scheduler attached\. (.+)$',text)
            assert opts.startswith('threshold='+str(threshold['threshold'] if knob=='threshold' else 4)+' ')
            assert 'adaptive=on adaptive_queue=16 reject=4 ' in opts
            assert ' cooldown_ms='+str(1 if knob=='cooldown' else 5)+' ' in opts
            assert f'budget_pct task/lock/cgroup={10 if knob=="budget" else 0}/0/0 ' in one(r'^LockBoost profile=(.+)$',text)
            final=text.split('final aggregate counters:\n')[-1]
            placements,grants=map(int,one(r'^path actions nest/short/strong/boost_denied=(\d+)/(\d+)/\d+/\d+',final))
            budget_deny=int(one(r'^boost budget deny task/lock/cgroup=(\d+)/\d+/\d+',final))
            rejects,cooldowns=map(int,one(r'^adaptive pressure/cpumask/cooldown=(\d+)/\d+/(\d+)',final))
        per_window=points(text)
        assert per_window==meta['windows']
        data[stem]=per_window
        trials=kernel_rows('P63ROUTE',text)
        assert [t['trial'] for t in trials]==list(range(8))
        for t in trials:
            assert t['pi']==int(pi) and t['base']==t['after']==t['before']==120
            assert t['waiting']==(19 if pi else 120)
            assert t['class_before']==t['class_after']==1+int(scx) and t['class_wait']==(3 if pi else 1+int(scx))
            assert (t['low_chk'],t['med_chk'])==(3777572519,4054221959)
            assert t['ns_req']<=t['ns_release']<=t['ns_low']<=t['ns_unlock']<=t['ns_acquire']
            raw_trials.append({'boot':stem,**t})
        solo=kernel_rows('P63SOLO',text)
        assert [s['batch'] for s in solo]==list(range(6))
        assert all(s['ops']==32768 and not s['locked'] and s['class']==1+int(scx) for s in solo)
        row={'boot':stem,'phase':phase,'block':block,'arm':arm,'knob':knob}
        boots.append({**row,'solo_wall_ns':median(s['wall_ns']/s['ops'] for s in solo[1:]),
            'solo_cpu_ns':median(s['cpu_ns']/s['ops'] for s in solo[1:]),
            'inversion_wait_us':median(t['ns_acquire']-t['ns_req'] for t in trials)/1000,
            'inversion_release_us':median(t['ns_acquire']-t['ns_release'] for t in trials)/1000,
            'host_cpu_s':meta['host_cpu_s'],'host_wall_s':meta['wall'],
            'nest':placements,'short_grants':grants,'task_budget_denied':budget_deny,
            'adaptive_pressure':rejects,'cooldown':cooldowns})
        for w,p in per_window.items():
            assert p['p99']<=p['p999'] and p['ops']>0 and p['tps']>0 and 0<p['jain']<=1
            loads.append({**row,'window':w,**p,
                'p99_lower_us':p['p99']//2,'p999_lower_us':p['p999']//2,
                'p999_n_ge_1000':int(p['ops']>=1000)})
    if not any(x['boot'].startswith('screen') for x in rejected):
        assert choose(data)==selected
    output.mkdir(parents=True,exist_ok=False)
    write(output/'workloads.csv',loads)
    write(output/'boots.csv',boots)
    write(output/'kernel-trials.csv',raw_trials)
    if rejected:write(output/'rejected.csv',rejected)
    paired=[]
    for w in windows:
        vals={(v['arm'],v['block']):v for v in loads if v['phase']=='baseline' and v['window']==w}
        for left,right in [('plain','coop'),('pi','both'),('plain','pi'),('coop','both'),('plain','both')]:
            for metric in ('tps','p99','p999','max_us','min_ops','guest_cpu_pct'):
                ratios=[100*(vals[right,b][metric]/vals[left,b][metric]-1) for b in range(1,5)
                        if (left,b) in vals and (right,b) in vals and vals[left,b][metric]>0]
                if ratios:
                    paired.append({'window':w,'left':left,'right':right,'metric':metric,
                         'pairs':len(ratios),'median_pct':median(ratios),'min_pct':min(ratios),'max_pct':max(ratios)})
    write(output/'paired.csv',paired)
    print(f'{len(boots)}/{len(freeze["plan"])} cold boots; {len(loads)} workload windows; selected {selected}')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('batch',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args();inspect(a.batch,a.out)
