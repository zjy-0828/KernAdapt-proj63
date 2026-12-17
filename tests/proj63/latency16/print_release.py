"""Print the fixed release rows and eligibility in a terminal without truncating flags."""
from argparse import ArgumentParser
from pathlib import Path
from acceptance import EVIDENCE, PRIMARY, ASSIST, LARGE, check, read, index

names={1:'mutex/inv',2:'mutex/multi',6:'rwsem/ww',9:'rwsem/w2',14:'rwlock/ww',17:'rwlock/w2',
       12:'rwsem/2M',20:'rwlock/2M'}

def report(folder):
    rows=index(read(folder/'key-cases.csv'),['id'])
    pairs=index(read(folder/'key-effects.csv'),['id','base','test','metric'])
    print('KernAdapt   /   proj63   /   Linux 6.18 x86_64   /   6 vCPU KVM   /   idle=poll')
    print('12 paired blocks   |   1,024 waits and 256 warm-ups per boot   |   4.8M iterations per holder')
    print('N Linux native    F KernAdapt default    L KernAdapt with CPU 2, FIFO 50 service')
    print('Attempt to acquisition. Each entry shows P50/P99. Positive percentages mean shorter waits.')
    failed=False
    for mapping,arms in ((PRIMARY,'NF'),(ASSIST,'NFL')):
        target=arms[-1]
        print()
        print('Native vs. KernAdapt' if arms=='NF' else 'Two readers with two medium-priority tasks')
        heads=[a+' (us)' for a in arms]+[a+'->'+target+' (%)' for a in arms[:-1]]
        print('case'.ljust(13)+''.join(x.rjust(18) for x in heads))
        print('-'*(13+len(heads)*18))
        for key,label in mapping.items():
            i=str(key)
            r=rows[i,]
            check(r['study']==label and int(r['loops'])==LARGE, 'wrong release group')
            def level(a):
                return '/'.join(f"{float(r[a+'_'+q+'_ns'])/1000:.2f}" for q in ('p50','p99'))
            def effect(a):
                x=[pairs[i,a,target,q] for q in ('p50','p99')]
                check(all(s['study']==label and s['blocks']=='12' for s in x),'incomplete pair')
                return '/'.join(f"{float(s['median_pct']):+.2f}" for s in x)+(
                    '' if all(s['timing_pass']=='True' for s in x) else '*')
            values=[level(a) for a in arms]+[effect(a) for a in arms[:-1]]
            failed |= any(x.endswith('*') for x in values)
            check(all(len(x)<18 for x in values),'widen the terminal columns')
            print(names[key].ljust(13)+''.join(x.rjust(18) for x in values))
    print()
    print(('* Timing check failed for marked comparisons. All samples retained.' if failed else
           'All displayed comparisons passed both timing checks. All samples retained.'))
    print('Reductions are medians of 12 paired changes.')
    print('stress: mutex + rwsem/2M     accept: other rows     rwlock: explicit sleepable task context')
    print('Full P50/P95/P99/max and gates: latency.csv and effects.csv in the acceptance directory.')

if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path,nargs='?',default=EVIDENCE/'acceptance')
    report(p.parse_args().folder)
