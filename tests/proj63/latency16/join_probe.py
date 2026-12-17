"""KernAdapt AI-assisted diagnostic only, #40 or #40+#56. Never use for timing.
xprio = reason | (entered guard-to-worker window << 8) | (entered via cleared slot << 9).
0 means no call observed. hnv is independent, never evidence of a specific sleep site.
"""
REASONS = dict(enumerate("""
no_call preflight no_worker entry_local entry_worker_prio entry_worker_running
h_need_resched lost_top join_owner_changed h_prio worker_prio worker_running worker_local
worker_vcpu reader_local reader_offcpu reader_prio reader_normal reader_need_resched
observation_deadline transition_8us iteration_limit switching_reader slot_still_live
""".split()))


def once(s, a, b):
    if s.count(a) != 1:
        raise ValueError(f'join probe anchor {a!r}')
    return s.replace(a, b)


def probe(files):
    name = 'kernel/locking/rtmutex.c'
    s = files[name].decode()
    if 'p63_join_event' in s or '&slots[1].guard);' not in files['kernel/locking/rwsem.c'].decode():
        raise ValueError('requires uninstrumented assisted join')
    i = s.index('static void proj63_wait_assist(')
    j = s.index('\n#endif\n}', i)
    f = s[i:j]
    retired = 'READ_ONCE(slot->task)' in f
    f = once(f, 'u64 limit, switching = 0;', '''u64 limit, switching = 0;
	unsigned int why = 21, path = 0;
	extern void p63_join_event(struct rt_mutex_base *, unsigned int);''')
    f = once(f, '\n		return;\n	worker =', '\n		return p63_join_event(guard, 1);\n	worker =')
    f = once(f, '\n		return;\n', '\n		return p63_join_event(guard, why);\n')
    a,b = f.split('	raw_spin_unlock_irq_wake(')
    # No repeated task-state loads. Preserve short-circuit order.
    def tag(x, term, code):
        return once(x, term, f'(({term}) && (why = {code}, true))')
    for n,term in enumerate(('!worker','task_cpu(worker) == raw_smp_processor_id()',
                              'READ_ONCE(worker->prio) != prio','READ_ONCE(worker->on_cpu)'),2):
        a=tag(a,term,n)
    for n,term in enumerate(('need_resched()', '!rt_mutex_waiter_is_top_waiter(join, waiter)',
                             'rt_mutex_owner(join) != worker','READ_ONCE(current->prio) != prio',
                             'READ_ONCE(worker->prio) != prio','READ_ONCE(worker->on_cpu)',
                             'task_cpu(worker) == raw_smp_processor_id()', 'vcpu_is_preempted(task_cpu(worker))',
                             'task_cpu(reader) == raw_smp_processor_id()', '!owner_on_cpu(reader)'),6):
        b=tag(b,term,n)
    if retired:
        b=once(b, 'if (READ_ONCE(slot->task))\n				break;', '''if (READ_ONCE(slot->task)) {
				why = 23;
				break;
			}
			path |= 512;''')
    else:
        b=once(b,'if (switching ||','if ((switching && (why = 22, true)) ||')
        for n,term in enumerate(('READ_ONCE(reader->prio) != prio',
                                 'READ_ONCE(reader->normal_prio) <= prio',
                                 'test_tsk_need_resched(reader)'),16):
            b=tag(b,term,n)
    b=tag(b,'now >= limit',19)
    b=tag(b,'now >= switching',20)
    f=a+'	raw_spin_unlock_irq_wake('+b
    f+='\n	p63_join_event(guard, why | path | (switching ? 256 : 0));'
    files[name]=(s[:i]+f+s[j:]).encode()


def bench(source):
    if b'p63_join_event' in source or b'p63_dispatch_event' in source:
        raise ValueError('conflicting probe')
    key=b'static void high(void)\n'
    hook=b"""
void p63_join_event(struct rt_mutex_base *guard, unsigned int code);
void p63_join_event(struct rt_mutex_base *guard, unsigned int code)
{
	struct record *r;

	if (current != workers[H].task)
		return;
	r = READ_ONCE(row);
	if (!r || (r->id != 12 && r->id != 20))
		return;
	if (guard != (r->id == 12 ? &bank.slots[1].guard : &typed.bank.slots[1].guard))
		code = 254;
	WRITE_ONCE(r->xprio, READ_ONCE(r->xprio) ? 255 : code);
}

"""
    return once(source,key,hook+key)


if __name__=='__main__':
    from pathlib import Path
    from collections import Counter,defaultdict
    import struct,re,sys
    print('boot,id,loops,reason,transition,retirement,hnv_nonzero,count')
    for name in sys.argv[1:]:
        d=Path(name)
        log=(d/'serial.log').read_text()
        n,warm=map(int,re.search(r'P63BEGIN n=(\d+) .*?warm=(\d+)',log).groups())
        count,stride=map(int,re.search(r'P63DUMP .*?rows=(\d+) stride=(\d+)',log).groups())
        raw=(d/'rows.bin').read_bytes()
        if stride!=57*8 or len(raw)!=count*stride: raise ValueError('bad dump')
        events=Counter()
        seen=defaultdict(int)
        for r in struct.iter_unpack('<57Q',raw):
            i,l,seq=r[:3]
            if i not in (12,20): continue
            if seq!=seen[i,l]: raise ValueError('bad sequence')
            seen[i,l]+=1
            code=r[28]
            if code>>10 or (code & 255) not in REASONS or (code & 512 and not code & 256):
                raise ValueError(f'unexpected xprio {code}')
            if seq>=warm:
                events[i,l,REASONS[code&255],int(bool(code&256)),int(bool(code&512)),int(bool(r[54]))]+=1
        if len(seen)!=4 or set(seen.values())!={n+warm} or not any(k[2]!='no_call' for k in events):
            raise ValueError('missing diagnostics or incomplete cases')
        for key,amount in sorted(events.items()):
            print(d.name,*key,amount,sep=',')
