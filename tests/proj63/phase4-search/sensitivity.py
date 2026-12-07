"""Counter-based positive controls on an independent set of cold guests."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from experiment import dump, sha

HERE = Path(__file__).resolve().parent
KNOBS = ['queue1', 'budget1', 'queue0-c5', 'queue0-c1']
OPTIONS = [
    '-Q 1 -R 1 -C 5 --boost-window-ms 20',
    '-Q 1 -R 1 -C 5 --boost-window-ms 20 --boost-task-budget-pct 1',
    '-Q 0 -R 1 -C 5 --boost-window-ms 20',
    '-Q 0 -R 1 -C 1 --boost-window-ms 20',
]


def run(d, main, lab):
    d.mkdir(parents=True, exist_ok=False)
    init = (HERE/'guest-init').read_text()
    key = '  ref) tuning="" ;;'
    assert init.count(key) == 1
    cases = '\n'.join(f'  {k}) tuning="{v}" ;;' for k,v in zip(KNOBS,OPTIONS))
    init = init.replace(key, cases)
    init = init.replace('for window in solo short0 short2 long0 long2;', 'for window in short2;')
    init = init.replace('threads=8; critical=20;', 'threads=24; critical=20;')
    (d/'init').write_text(init)
    listing = re.sub(r'^file /init \S+ ', f'file /init {d/"init"} ', (main/'root.list').read_text(), flags=re.M)
    (d/'root.list').write_text(listing)
    root = d/'root.cpio'
    with root.open('xb') as f:
        subprocess.run([str(lab/'kernels/build-native/usr/gen_init_cpio'),'-t','0',str(d/'root.list')], stdout=f, check=True)
    plan = [(b,k) for b,order in enumerate([KNOBS,KNOBS[::-1]],1) for k in order]
    command = json.loads((main/'screen-1-both-ref.json').read_text())['cmd']
    command[command.index('-initrd')+1] = str(root)
    dump(d/'freeze.json',dict(plan=plan,options=dict(zip(KNOBS,OPTIONS)),command=command,
                              elf=sha(lab/'fast-tool/scx_lockcoop'),cpio=sha(root)))


def execute(d, main, lab):
    import importlib.util
    source = HERE.parent/'mutex-vm/run.py'
    sys.path.insert(0,str(source.parent))
    spec = importlib.util.spec_from_file_location('mutex_boot',source)
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    _,env,_=module.qemu_command(lab.parent,'tcg')
    config=json.loads((d/'freeze.json').read_text())
    results=[]
    for b, k in config['plan']:
        cmd=config['command'][:]
        stem=f'sensitivity-{b}-{k}'
        cmd[-1]=re.sub(r'route.id=\S+',f'route.id={stem}',cmd[-1])
        cmd[-1]=re.sub(r'route.knob=\S+',f'route.knob={k}',cmd[-1])
        raw=d/(stem+'.serial.txt')
        with raw.open('xb') as f:
            try:rc=subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=120).returncode
            except subprocess.TimeoutExpired:rc='timeout'
        text=raw.read_text()
        status='PASS' if f'ROUTE_DONE id={stem} arm=both active=enabled final=disabled' in text and rc==0 and 'reboot: Power down' in text and not re.search(r'Kernel panic|BUG:|Oops:|WARNING:.* at ',text) else 'FAIL'
        record=dict(block=b,knob=k,rc=rc,sha=sha(raw),cmd=cmd,status=status)
        dump(d/(stem+'.json'),record)
        if status=='PASS':
            final=text.split('final aggregate counters:\n')[1]
            nests,shorts=re.search(r'path actions nest/short/strong/boost_denied=(\d+)/(\d+)',final).groups()
            r,cd=re.search(r'adaptive pressure/cpumask/cooldown=(\d+)/\d+/(\d+)',final).groups()
            budget=re.search(r'boost budget deny task/lock/cgroup=(\d+)',final)[1]
            assert 'Threads          : 24' in text and 'Hog threads      : 2' in text
            assert f' task/lock/cgroup={1 if k=="budget1" else 0}/0/0' in text
            assert f' adaptive_queue={0 if k.startswith("queue0") else 1} reject=1 ' in text
            assert f' cooldown_ms={1 if k.endswith("c1") else 5} ' in text
            record.update(nest=int(nests),grants=int(shorts),rejects=int(r),
                          cooldown=int(cd),budget_deny=int(budget),
                          tps=float(re.search(r'Throughput +: ([0-9.]+)',text)[1]),
                          p99_us=int(re.search(r'Lock wait p99 +: (\d+)',text)[1]))
        results.append(record)
        print(stem,status,flush=True)
    dump(d/'summary.json',results)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('output',type=Path);p.add_argument('main_batch',type=Path);p.add_argument('lab',type=Path)
    a=p.parse_args()
    run(a.output,a.main_batch,a.lab)
    execute(a.output,a.main_batch,a.lab)
