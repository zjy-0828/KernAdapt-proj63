"""Verify every sensitivity counter and the final benchmark result against its raw boot."""
import json,re,sys
from pathlib import Path
from experiment import sha

def verify(directory):
    manifest=json.loads((directory/'freeze.json').read_text())
    summary=json.loads((directory/'summary.json').read_text())
    assert [(r['block'],r['knob']) for r in summary]==[tuple(x) for x in manifest['plan']]
    seen=set()
    for item in summary:
        name=f"sensitivity-{item['block']}-{item['knob']}"
        serial=directory/(name+'.serial.txt')
        assert sha(serial)==item['sha'] and item['sha'] not in seen
        seen.add(item['sha'])
        meta=json.loads((directory/(name+'.json')).read_text())
        assert all(item[k]==v for k,v in meta.items()) and item['rc']==0 and item['status']=='PASS'
        text=serial.read_text()
        assert f'ROUTE_DONE id={name} arm=both active=enabled final=disabled' in text
        assert text.count('ROUTE_ATTACHED ops=lockcoop seq=1')==text.count('reboot: Power down')==1
        portion=text.split('P4_BEGIN short2\n')[1].split('P4_END short2')[0]
        assert re.search(r'Threads +: 24$',portion,re.M) and re.search(r'Hog threads +: 2$',portion,re.M)
        assert float(re.search(r'Throughput +: ([0-9.]+)',portion)[1])==item['tps']
        assert int(re.search(r'Lock wait p99 +: (\d+)',portion)[1])==item['p99_us']
        counters=text.split('final aggregate counters:\n')[1]
        for pattern,fields in [(r'path actions nest/short/strong/boost_denied=(\d+)/(\d+)',('nest','grants')),
                    (r'adaptive pressure/cpumask/cooldown=(\d+)/\d+/(\d+)',('rejects','cooldown')),
                    (r'boost budget deny task/lock/cgroup=(\d+)',('budget_deny',))]:
            assert [int(v) for v in re.search(pattern,counters).groups()]==[item[k] for k in fields]
    print(len(seen),'verified calibration boots')

if __name__=='__main__':
    verify(Path(sys.argv[1]))
