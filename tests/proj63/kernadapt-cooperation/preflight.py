#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only x86 KVM topology and build preflight. No downloads, installs or sysctl writes."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

CPU=Path('/sys/devices/system/cpu')
KVM=Path('/dev/kvm')
TOOLS=('make gcc clang-14 llvm-strip-14 ar ld objcopy nm perl bc bison flex pahole file '
       'patch xz tar gzip git sha256sum pkg-config python3 awk sed grep ldd taskset flock').split()


def probe(cmd,env=None):
    try:
        p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=10,env=env)
        return dict(code=p.returncode,first_line=next(iter(p.stdout.strip().splitlines()),''))
    except (subprocess.SubprocessError,OSError) as e:
        return dict(code=-1,first_line=str(e))


def read(name):
    p=Path(name)
    return p.read_text().strip() if p.is_file() else None


def cpuinfo(n):
    base=CPU/('cpu%d'%n)
    topo=base/'topology'
    nodes=list(base.glob('node[0-9]*'))
    return dict(cpu=n,package=read(topo/'physical_package_id'),die=read(topo/'die_id'),
        core=read(topo/'core_id'),siblings=read(topo/'thread_siblings_list'),
        node=nodes[0].name if nodes else 'unknown',
        cache=[dict(level=read(p/'level'),type=read(p/'type'),shared=read(p/'shared_cpu_list'))
               for p in sorted((base/'cache').glob('index*'))],
        governor=read(base/'cpufreq/scaling_governor'))


def choose(topology,main=None,pin=None):
    # Pick one logical CPU per physical core in one node, including the main thread.
    usable={x['cpu']:x for x in topology if x['siblings'] is not None}
    groups={}
    for n,r in sorted(usable.items()):
        groups.setdefault(r['node'],{}).setdefault(r['siblings'],n)
    candidates=sorted(groups.values(),key=lambda group:-len(group))
    if pin is None and main is None:
        if not candidates or len(candidates[0])<7:
            raise ValueError('need seven disjoint cores in one NUMA node or explicit placement')
        order=list(candidates[0].values())
        return order[0],order[1:7]
    if pin is None or main is None or len(pin)!=6:
        raise ValueError('set KA_MAIN_CPU and all six KA_CPUS together')
    workers=[main,*pin]
    if not set(workers)<=usable.keys() or len({usable[n]['siblings'] for n in workers})!=7:
        raise ValueError('duplicate, unavailable, or SMT-sibling CPUs')
    return main,pin


def report():
    errors=[]
    notes=[]
    def check(condition,reason):
        if not condition:
            errors.append(reason)
    topology=[cpuinfo(k) for k in sorted(os.sched_getaffinity(0))]
    main,pin=None,[]
    try:
        got=os.getenv('KA_CPUS')
        main,pin=choose(topology,int(os.environ.get('KA_MAIN_CPU',0)) if got is not None else None,
                        list(map(int,got.split(','))) if got is not None else None)
        if len({q['node'] for q in topology if q['cpu'] in [main,*pin]})>1:
            notes.append('explicit cross-node placement: report separately')
    except ValueError as e:
        errors.append(str(e))
    check(platform.machine()=='x86_64','x86_64 required')
    check(sys.version_info>=(3,10),'Python 3.10+')
    check(platform.system()=='Linux','Linux only')
    api=None
    try:
        with KVM.open('r+b',buffering=0) as f:
            api=fcntl.ioctl(f,0xae00,0)  # KVM_GET_API_VERSION. No VM creation.
        check(api==12,'unsupported KVM API')
    except OSError as e:
        errors.append(str(e))
    programs={t:shutil.which(t) for t in TOOLS}
    for cmd,path in programs.items():
        check(path is not None,'missing '+cmd)
    tools={t:probe([t,'--version']) for t in ('gcc','clang-14','make','pahole','ld','python3','perf')}
    for name in ('libelf','zlib','openssl'):
        check(probe(['pkg-config','--exists',name])['code']==0,'missing development files for '+name)
    if tools['perf']['code']:
        notes.append('perf unavailable; do not infer cache events')
    if not Path('/sys/bus/event_source/devices/cpu').exists():
        notes.append('no cpu PMU exposed under the usual name; verify hardware support separately')
    busy=Path(os.getenv('BUSYBOX','/usr/bin/busybox'))
    bb=probe(['file','-L',str(busy)])
    check('statically linked' in bb['first_line'],'set BUSYBOX to a static binary')
    q=Path(os.environ.get('QEMU_ROOT',Path.home()/'proj63-runtime/qemu/usr'))
    if not q.exists() and 'QEMU_ROOT' not in os.environ:
        q=Path('/usr')
    lib=q/'lib/x86_64-linux-gnu'
    env={**os.environ}
    if q!=Path('/usr'):
        env.update(LD_LIBRARY_PATH=f'{lib}:{q.parent}/lib/x86_64-linux-gnu',QEMU_MODULE_DIR=str(lib/'qemu'))
    qemu=probe([str(q/'bin/qemu-system-x86_64'),'--version'],env)
    check(qemu['code']==0,'no usable qemu-system-x86_64')
    check((q/'share/seabios/bios-256k.bin').is_file() and (q/'share/qemu').is_dir(),'QEMU firmware tree')
    archive=Path(os.environ.get('LINUX_TAR',Path.home()/'proj63-runtime/cache/linux-6.18.tar.xz'))
    check(archive.is_file(),'set LINUX_TAR to the pinned Linux 6.18 tar.xz')
    target=Path(os.environ.get('KA_LAB',Path(__file__).resolve().parents[3]/'results/coop')).resolve()
    ancestor=next(d for d in (target,*target.parents) if d.is_dir())
    free=shutil.disk_usage(ancestor).free
    if free<20*2**30:
        notes.append('less than 20 GiB free in build storage')
    check(not any(c.isspace() for c in str(target)+str(Path(__file__).resolve())),
          'kernel / gen_init_cpio work paths must be free of whitespace')
    return dict(kernel=platform.release(),machine=platform.machine(),kvm_api=api,
        wsl='microsoft' in platform.release().lower(),cpu_model=next(
            (s.split(':')[-1].strip() for s in read('/proc/cpuinfo').splitlines() if s.startswith('model name')),None),
        ram=read('/proc/meminfo').splitlines()[0],available_cores=len({q['siblings'] for q in topology}),
        topology=topology,main=main,pin=pin,numa=read('/sys/devices/system/node/online'),
        smt=read(CPU/'smt/active'),perf_paranoid=read('/proc/sys/kernel/perf_event_paranoid'),
        perf_devices=sorted(p.name for p in Path('/sys/bus/event_source/devices').glob('*')),
        host_btf=Path('/sys/kernel/btf/vmlinux').exists(),host_scx=read('/sys/kernel/sched_ext/state'),
        versions=tools,tools=programs,firmware=str(q),qemu=qemu,busybox=bb,
        archive=str(archive),lab=str(target),free_bytes=free,notes=notes,errors=errors)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path)
    p.add_argument('--pins',action='store_true')
    a=p.parse_args()
    d=report()
    data=json.dumps(d,ensure_ascii=False,indent=2)+'\n'
    if a.out:
        with a.out.open('x') as f:
            f.write(data)
    if not a.pins:
        print(data,end='')
    for reason in d['notes']+d['errors']:
        print(reason,file=sys.stderr)
    if d['errors']:
        sys.exit(2)
    if a.pins:
        print(d['main'],','.join(map(str,d['pin'])))
