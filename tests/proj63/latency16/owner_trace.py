"""Trace X in the displaced-owner loop. Dedicated 2/3 guests only.

No lock acquisition times from this build enter the study tables. L1 is
absent in both cases. Use its first five fields for the exit code, elapsed
diagnostic interval, remaining iterations, X priority and X voluntary
switch count during take(). Timeout reasons remain distinct.
"""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import re
import struct
import sys
from statistics import median


def change(s, old, new):
    if s.count(old)!=1:
        raise ValueError('owner observation site '+repr(old))
    return s.replace(old,new)


def probe(files):
    key='kernel/locking/rtmutex.c'
    s=files[key].decode()
    i=s.index('static noinline bool proj63_late_owner(')
    j=s.index('\n}\n#endif',i)
    x=s[i:j]
    x=change(x, 'u64 until = ktime_get_ns() + ', 'u64 start = ktime_get_ns(), until = start + ')
    x=change(x,'int cpu, prio;', '''int cpu, prio, why = 1;
	extern void p63_owner_trace(struct rt_mutex_base *, int, u64, unsigned int);''')
    x=change(x, 'if (need_resched())', 'if (need_resched() && (why = 3, true))')
    at='retry = !READ_ONCE(lock->waiters.rb_leftmost);'
    if 'retry = !first;' in x:
        at='retry = !first;'
    x=change(x,at,at+'\n\t\t\twhy = retry ? 4 : 5;')
    for n,tag in enumerate(('rt_mutex_owner(lock) != owner','cpu == raw_smp_processor_id()',
                            'vcpu_is_preempted(cpu)','READ_ONCE(owner->on_cpu)',
                            '!task_is_running(owner)','!READ_ONCE(owner->on_rq)',
                            '!rt_prio(prio)','READ_ONCE(owner->normal_prio) <= prio',
                            'READ_ONCE(owner->prio) > READ_ONCE(current->normal_prio)'),6):
        x=change(x,tag,f'(({tag}) && (why = {n}, true))')
    if 'rekey--;' in x:
        # Code bit 4 records entering the bounded empty-tree path. Do not
        # confuse a later time limit with the earlier transient condition.
        x=change(x,'rekey--;','rekey--;\n\t\t\t\twhy = 1;')
    x=change(x, 'return retry;',
             'p63_owner_trace(lock, left ? why : 2, ktime_get_ns() - start, left);\n\treturn retry;')
    if 'rekey--;' in x:
        x=change(x,'left ? why : 2,','(left ? why : 2) | (rekey != 64 ? 16 : 0),')
    files[key]=(s[:i]+x+s[j:]).encode()


def bench(source):
    x=source.decode()
    mark='static void extra(void)\n{'
    x=change(x,mark,'''void p63_owner_trace(struct rt_mutex_base *, int, u64, unsigned int);
void p63_owner_trace(struct rt_mutex_base *lock, int why, u64 ns, unsigned int left)
{
	struct record *r;

	if (current != workers[X].task || lock != &primary.rtmutex)
		return;
	r = READ_ONCE(row);
	if (!r || (r->id != 2 && r->id != 3))
		return;
	WRITE_ONCE(r->l[1].held, READ_ONCE(r->l[1].held) ? 255 : why);
	WRITE_ONCE(r->l[1].start, ns);
	WRITE_ONCE(r->l[1].end, left);
	WRITE_ONCE(r->l[1].released, READ_ONCE(current->prio));
}
''' +mark+'\n\tunsigned long switches;')
    at='\tsmp_store_release(&row->xtry, ktime_get_ns());'
    x=change(x,at,'\tswitches = current->nvcsw;\n'+at)
    at='\trow->xgot = ktime_get_ns();'
    if 'retry = !first;' in x:
        at='retry = !first;'
    x=change(x,at,at+'\n\trow->l[1].cpu = current->nvcsw - switches;')
    return x.encode()


REASON='no_call time_limit iteration_limit resched empty_tree displaced owner_change same_cpu vcpu running sleeping dequeued no_rt normal_prio lost_boost'.split()


def collect(boot):
    v=defaultdict(list)
    log=(boot/'serial.log').read_text()
    n,warm=map(int,re.search(r'P63BEGIN n=(\d+) .*?warm=(\d+) mask=c ',log).groups())
    obj=json.loads((boot/'result.json').read_text())
    assert obj['ok'] and 'P63XM ' in log and obj['stride']==456
    raw=(boot/'rows.bin').read_bytes()
    assert obj['rows']==(n+warm)*4 and len(raw)==obj['rows']*456
    grouped=defaultdict(int)
    for r in struct.iter_unpack('<57Q',raw):
        i,l,k=r[:3]
        code,elapsed,left,prio,xnv=r[16:21]
        gap=bool(code & 16)
        code &= ~16
        assert not gap or boot.name in ('trace-rekey','trace-rekey-wide')
        assert i in (2,3) and k==grouped[i,l] and code<len(REASON)
        grouped[i,l]+=1
        if k<warm:continue
        v[i,l,('after_gap_' if gap else '')+REASON[code]].append((elapsed,prio==19,xnv>0,r[54]>0,r[3]-r[24]))
    assert len(grouped)==4 and set(grouped.values())=={n+warm}
    for key,a in sorted(v.items()):
        x=list(zip(*a))
        yield (boot.name,*key,len(a),median(x[0]),sum(x[1]),sum(x[2]),sum(x[3]),median(x[4]))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('boots',type=Path,nargs='+')
    w=csv.writer(sys.stdout,lineterminator='\n')
    w.writerow('boot id loops exit n duration_p50_ns x_boost80 x_switched h_switched lead_p50_ns'.split())
    for path in p.parse_args().boots:
        w.writerows(collect(path))
