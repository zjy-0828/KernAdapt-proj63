#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bind each phase to the preceding inputs and the review checkout, offline."""
from pathlib import Path
from subprocess import check_output
import argparse
from archive import SOURCE,sha
from formal import ALL,HERE,ROOT,plan_at,series
from receipt import read,require

ORIGINAL='c69ae749f5a18ce993204f8be65c1d57e7a2da86'
BASE='cd8fd1f21c1cbea006d4436ff505e80a8b135623'
SEALED='6a5e8b2b2db6e75fa4e83ea9619a26ef936cac0e'
FREEZE=SOURCE/'freeze'
REG=SOURCE/'registration'
PUBLIC_BASE = '0d98f9736243c937f87b2ad4d23aa33645ffd910'
# Exact object modes and IDs for the navigation update. All other protected
# paths must retain their study and Q identities, including every kernel patch.
PUBLIC_CHANGES = {
    'AGENTS.md': None,
    'NOTICE.md': '100644 blob 606d6c8e40faaa1b0213d6515eaf17eb14f038ea',
    'evidence/proj63/2026-12-16-latency/acceptance/topic.md': '100644 blob 8f3436f806bafae7e50d39ae8882b54f0c651460',
    'kernel/patches/README.md': '100644 blob 8899de8c74c2dc0034a0e8828e82a92f78f9746f',
    'kernel/patches/p0-1215/README.md': '100644 blob 3198d28fda7a2b3a61e4239cbbac789479b8491e',
    'kernel/patches/p0-1215/SHA256SUMS': '100644 blob ac41e4332ddb36e3a3a9a8ff87cc48dffdf587e1',
    'kernel/patches/stage3/Q.md': '100644 blob 4174093ff49a425050553d9a4e1075dba1f8bacc',
    'kernel/patches/stage3/README.md': '100644 blob b679baeb9ea16e804e3af0fb306b317e538e041b',
    'kernel/patches/stage3/plain.sh': '100644 blob 50fe4e642a1795e73fcdb0831f27e2ff3bf4247b',
    'kernel/patches/stage3/prepare.py': '100644 blob 725050a3e7a36baf98fbf2de4bdd6f66d9186d19',
    'kernel/patches/stage3/qplain.sh': '100644 blob d17715ed5e152af6efca783cb037347cf40750b7',
}
# Byte-identical build and replay inputs moved to their functional directories.
INPUTS = {
    'evidence/proj63/2026-12-20-stage3/series-source.json': '100644 blob 66e5e8ba6f52d7aeb01172038e78c97141201c39',
    'tests/proj63/stage3/model/readers_check.py': '100644 blob fc8a9846922367f585546e475324500e1b1ffda5',
    'tests/proj63/stage3/model/readers_sc.py': '100644 blob e55888b9b0996a9f4f2aeb6f6f95f166c5c6dc9a',
    'tests/proj63/stage3/review/review.json': '100644 blob 3c79a812857a4f6d62a21cb5990ccd3097a49086',
    'tests/proj63/stage3/review/review.patch': '100644 blob b747f6d0244a8d6c790cec5f58aa9f35f0d7c03e',
    'tests/proj63/stage3/soak/host.py': '100644 blob 1150eee15cac757ff2603c5e6bb230c82a800a29',
    'tests/proj63/stage3/soak/intervals.py': '100644 blob 347424ee1185cf7caeea77a4217c82656d9187b4',
    'tests/proj63/stage3/udf/full/build2.sh': '100644 blob 112ecc2683e9dc14e58a21c1e7c0003675af47b1',
    'tests/proj63/stage3/udf/full/compose2.py': '100644 blob 02d8c951871263f01d8c616accdedde39429f44c',
    'tests/proj63/stage3/udf/full/drive.py': '100644 blob e1bb7c9360ee6fcd05e4495c9b02b7a91c95e282',
    'tests/proj63/stage3/udf/replay42.py': '100644 blob 852b7fc47d0f73abd665465b6bb198ad4e79f973',
    'tests/proj63/stage3/udf/udfguest.py': '100644 blob e5a36759205a3693e46ace906f807a7998795def',
}


def git(*args):
    return check_output(['git','--no-replace-objects','-c','core.quotepath=false',*args],cwd=ROOT)


def provenance():
    git('merge-base','--is-ancestor',BASE,SEALED)
    git('merge-base','--is-ancestor',SEALED,'HEAD')
    require(git('diff','--name-status',ORIGINAL,BASE,'--','src')==
            (FREEZE/'original-src.tsv').read_bytes(),'original to accepted source delta')
    require(git('diff','--name-status',BASE,SEALED,'--','src')==
            (FREEZE/'special-src.tsv').read_bytes(),'accepted to study source delta')
    # Keep the experimental source inventory intact. Only the offline
    # policy audit and its regression test changed after the study.
    require(git('diff','--name-status',SEALED,'HEAD','--','src')==
            b'M\tsrc/agent/policy_audit.py\nM\tsrc/agent/tests/test_policy_audit.py\n',
            'unexpected post-study source delta')
    deny=['kernel','patches','tests/cooperation','src/flowcausal','log/cooperation',
          'tests/proj63/latency16','evidence/proj63/2026-12-16-latency',
          'AGENTS.md','NOTICE.md','LICENSE']
    # Only the eleven additions in the reviewed Q subtree are permitted.
    # Compare full object IDs, modes and paths, without rename inference.
    q='90237659bff5eab606ea7b98842b6d926456eecf'
    git('merge-base','--is-ancestor',q,PUBLIC_BASE)
    git('merge-base','--is-ancestor',PUBLIC_BASE,'HEAD')
    delta=('diff','--raw','--no-abbrev','--no-renames',BASE)
    expected=git(*delta,q,'--','kernel/patches/stage3').splitlines()
    require(len(expected)==11 and all(b' A\t' in row for row in expected)
            and git(*delta,q,'--',*deny).splitlines()==expected,
            'historical evidence / lock layer drift')
    # The sole intervening edit in these paths was the instructions file
    # at 5ebdbd0. Verify both object IDs, both modes, the status and name.
    instruction_edit = (b':100644 100644 1a3f7b3b1d8fe1e75d657bc980432bb1ca172f04 '
                        b'3a93c6aa460f5778446d61f17486a8c97ee191f1 M\tAGENTS.md\n')
    require(git('diff','--raw','--no-abbrev','--no-renames',q,PUBLIC_BASE,
                '--',*deny) == instruction_edit, 'unrecorded pre-publication change')
    changed = git('diff','--no-renames','--name-only',PUBLIC_BASE,'HEAD','--',*deny)
    require(set(changed.decode().splitlines()) == PUBLIC_CHANGES.keys(),
            'unexpected change to the protected paths')
    pinned = {**PUBLIC_CHANGES, **INPUTS}
    entries = git('ls-tree','-r','-z','HEAD','--',*pinned).decode().split(chr(0))
    objects = {path: meta for entry in entries if entry
               for meta, path in [entry.split(chr(9), 1)]}
    require(objects == {p: v for p, v in pinned.items() if v is not None}
            and not git('diff','--name-only','HEAD','--',*deny,*INPUTS),
            'published input, mode or documentation drift')
    require(not git('diff','--name-only','HEAD','--','src',str(HERE),str(SOURCE)),
            'uncommitted research code or evidence')
    def section(data):
        key='## 与 Linux 原生锁的时延对比'.encode()
        end='## 三类锁的核心设计'.encode()
        require(data.count(key)==data.count(end)==1,'missing or repeated historical section')
        return data[data.index(key):data.index(end)]
    # The old table moved down one directory. Only the relative prefix
    # and the blank line before the former next section may change.
    table = 'docs/原生锁时延原表.md'
    frozen = section(git('show', BASE + ':README.md'))
    expected_table = frozen.replace(b'](', b'](../').removesuffix(b'\n')
    require((ROOT / table).read_bytes() == expected_table,
            'P99 text or source links changed')
    home = (ROOT / 'README.md').read_text(encoding='utf-8')
    chart = 'evidence/proj63/2026-12-16-latency/acceptance/showcase.png'
    require(f']({table})' in home and any(
            line.startswith('![') and line.endswith(f']({chart})')
            for line in home.splitlines()), 'missing P99 table link or inline chart')
    # Allow updating the architecture, experimental additions and navigation
    # while keeping the historical lock design and measurement sections exact.
    doc='proj63-Linux锁优先级传递.md'
    old,new=git('show',BASE+':'+doc),(ROOT/doc).read_bytes()
    for lower,upper in ((6,11),(12,14)):
        a,b=[f'<a id="sec{i:02}"></a>'.encode() for i in (lower,upper)]
        require(all(t.count(a)==t.count(b)==1 and t.index(a)<t.index(b) for t in (old,new)),
                'missing or repeated measurement section')
        expected = old[old.index(a):old.index(b)]
        if lower == 12:
            # Only replace the three retired review links with primary evidence.
            for label, path in (
                ('饱和写压', '07-route-stage3/README.md'),
                ('旧版线程态 rwlock', '07-route-rwlock/REPORT.md'),
                ('旧版独立微负载', '06-compat-fair-perf-recheck/paired-performance.csv'),
            ):
                marker = f'[{label}]('.encode()
                require(expected.count(marker)==1, 'missing study link')
                start = expected.index(marker)+len(marker)
                end = expected.index(b')', start)
                expected = expected[:start]+b'evidence/proj63/2026-12-'+path.encode()+expected[end:]
        require(expected == new[new.index(a):new.index(b)],
                'historical lock or timing sections changed')
    print('Original source delta, study delta, historical lock trees and P99 section verified')


def phase(folder,seen,host,prev,expected,*,exclude=None,cases=None):
    spans=[]
    files={f for f in folder.rglob('identity.json') if exclude is None or exclude not in f.parents}
    if cases is not None:
        paths={folder/case['key']/arm/'boot/identity.json' for case in cases
               for arm in ('observe',*case['order'],'confirm')}
        require(paths==files,'unexpected control paths in '+folder.name)
        summary=read(folder/'summary.json')
        require(set(summary)=={case['key'] for case in cases} and
                all(summary[k]['closure']==sha(folder/k/'closed.json') for k in summary),
                'missing or inconsistent batch closure in '+folder.name)
    for f in files:
        ident=read(f)
        r=read(f.parent/'result.json')
        s=r['files']['serial.log']
        require(r['ok'] and s not in seen and ident['host_boot']==host,'reused or foreign boot')
        seen.add(s)
        start=r['start_mono_ns']
        require(start==ident['start_mono_ns']<r['end_mono_ns'],'invalid timestamps')
        spans.append((start,r['end_mono_ns']))
    require(len(spans)==expected,'wrong size for '+folder.name)
    for start,end in sorted(spans):
        require(start>prev,'phase overlap or out of order '+folder.name)
        prev=end
    return prev


def compare(folder,name,control=False):
    for k in ['plan.json','plan.sha256']+(['training.json'] if control else []):
        require(sha(folder/k)==sha(REG/name/k),'registration mismatch '+name+' '+k)


def custody(qualified,data=None,*,snapshot=False):
    qa,pilot=[qualified/n for n in ('qa3','pilotB')]
    sources=[sha(d/'summary.json') for d in (qa,pilot)]
    require(sources==[sha(SOURCE/'qualification'/n) for n in ('diagnostic.json','pilot.json')],
            'qualification summaries differ')
    plans=[]
    for n in ALL:
        p=plan_at(REG/n,False)
        require(p['names']==[n] and p['scenes']=={n:series(n)} and p['qualifications']==sources,
                'different qualification or scene '+n)
        scripts={'formal','guest','metrics','raw','pilot','suite','receipt','actions','reader','stream'}
        require(p['code']=={s+'.py':sha(HERE/(s+'.py')) for s in scripts},'frozen source drift')
        if not snapshot:
            for k in p['code']:
                require(git('show',p['revision']+':'+str(HERE.relative_to(ROOT)/k))==
                        (HERE/k).read_bytes(),'worktree mismatch vs pre-registration '+k)
        plans.append(p)
    host=plans[0]['host_boot']
    require(all((p['host_boot'],p['artifacts'],p['pin'])==
                (host,plans[0]['artifacts'],plans[0]['pin']) for p in plans),'mixed design')
    seen=set()
    end=phase(qa,seen,host,0,120)
    end=phase(pilot,seen,host,end,40)
    require(end<min(p['prepared_mono'] for p in plans),'plan preceded qualification')
    print('Eight frozen plans, source digests and 160 prior boots verified')
    if data is None:
        return
    end=max(p['prepared_mono'] for p in plans)
    for n in ALL:
        d=data/n/('formal-'+n)
        compare(d,n)
        end=phase(d,seen,host,end,56 if n.startswith('r') else 84)
    from control import ka,SETUPS,frozen_code
    held=data/'held/control'
    compare(held,'control',True)
    c=read(held/'plan.json')
    require(c['names']==list(SETUPS) and [c['qa'],c['pilot']]==sources and c['code']==frozen_code()
            and c['artifacts']==plans[0]['artifacts'] and c['host']==host and c['pin']==plans[0]['pin']
            and c['ts']>end,'control source or chronology mismatch')
    require(read(held/'training.json')==ka.calibrate(read(pilot/'summary.json')),'pilot support mismatch')
    resumed=held/'resumed'
    if (REG/'resumed').exists() or resumed.exists():
        from resume_control import CUT,REJECT,binding
        # The continuation binds the exact five-entry historical receipt.
        # Only the first three entries are measurements. The last two were
        # typesetting materials, preserved in the earlier Git tree.
        interrupted=SOURCE/'wip'
        registered=(interrupted/'SHA256SUMS').read_bytes().splitlines(keepends=True)
        require(len(registered)==5 and
                (interrupted/'control.sha256').read_bytes()==b''.join(registered[:3]),
                'interrupted archive differs from its registered inputs')
        compare(resumed,'resumed',True)
        new=read(resumed/'plan.json')
        require(new['host']!=host and new['utc']>c['utc'] and
                new==dict(c,host=new['host'],ts=new['ts'],utc=new['utc'],continuation=binding(held)),
                'unbound continuation or changed holdout design')
        # Same serial set, distinct monotonic epochs. Only the first contains EMFILE.
        phase(held,seen,host,c['ts'],388,exclude=resumed,cases=[REJECT,*c['batches'][:CUT]])
        phase(resumed,seen,new['host'],new['ts'],105,cases=c['batches'][CUT:])
        print('Two registered control segments verified: 388 initial and 105 resumed boots')
    else:
        phase(held,seen,host,c['ts'],493)
    print('All',len(seen),'serials unique and sequential within each host boot')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qualified',type=Path)
    parser.add_argument('--data',type=Path)
    parser.add_argument('--snapshot',action='store_true',help='compare current data only, no Git ancestry')
    args=parser.parse_args()
    if args.snapshot:
        print('Snapshot only: no Git object, historical tree, or ancestry checks')
    else:
        provenance()
    custody(args.qualified,args.data,snapshot=args.snapshot)
