"""F + #39 with or without #45 DIAG only, never for timing. probe(files) and bench(source_bytes).

For typed 17/20/26/27 only, xprio (word 28, zero based) is the event.
Low byte uses REASONS. Zero means no drain observed, 255 duplicate.
On reason 2, 12 or 13, bytes 1 and 2 sample guard 0 and guard 1 under
RCU immediately AFTER the original decision. Bits in each byte:
0 valid owner, 1 task_curr, 2 on_cpu, 3 need_resched, 4 runnable state,
5 on_rq, 6 task_curr again, 7 on_cpu again. Non-atomic observations.
The decisive operand is sampled first (a for direct, y for y-running).
An on_cpu task already different from rq->curr suggests switch-out.
Pending reschedule alone does not establish that a switch will happen.
On 2 or 13 only, with pinned actors bits 24/25 say CPU1/2's current task is M0/M1
at the callback. Bit 26 on reason 2 is a post-decision assist-ready
sample since direct bypasses the ready and writer-priority checks. This later sample never drives the decision. For a
successful dispatch the callback runs only after joining the helper.
Bit 27 = #45 vetoed direct on a, bit 28 = #45 passed the extra y test.
These bits indicate a decision arm taken, not necessarily a successful job.
"""
REASONS = {
    0: 'no_drain', 1: 'dispatched', 2: 'direct_second',
    3: 'no_assist', 4: 'state', 5: 'count', 6: 'not_ready',
    7: 'writer_not_rt', 8: 'writer_policy', 9: 'writer_normal',
    10: 'writer_effective', 11: 'writer_local', 12: 'owner_or_tag',
    13: 'y_running_no_resched', 14: 'x_state', 15: 'y_state',
    16: 'x_off_rq', 17: 'y_off_rq', 18: 'same_cpu', 19: 'x_on_service',
    20: 'x_prio', 21: 'y_prio', 22: 'x_changed', 23: 'y_changed',
    24: 'count_changed', 255: 'duplicate',
}


def once(s, old, new):
    if s.count(old) != 1:
        raise ValueError(f'dispatch anchor {old!r}')
    return s.replace(old, new)


HELPER = """
#ifdef PROJ63_RWSEM_ASSIST_AVAILABLE
extern void p63_dispatch_event(struct rwbase_rt *, unsigned int);

static unsigned int p63_dispatch_bits(struct task_struct *p)
{
	unsigned int v = 1;

	if (!p)
		return 0;
	v |= !!task_curr(p) << 1;
	v |= !!READ_ONCE(p->on_cpu) << 2;
	v |= !!test_tsk_need_resched(p) << 3;
	v |= !!task_is_running(p) << 4;
	v |= !!sched_task_on_rq(p) << 5;
	v |= !!task_curr(p) << 6;
	v |= !!READ_ONCE(p->on_cpu) << 7;
	return v;
}
#endif

"""


def probe(files):
    name = 'kernel/locking/rwsem.c'
    s = files[name].decode()
    if 'proj63_assist_idle(' not in s or 'p63_dispatch_event' in s:
        raise ValueError('requires uninstrumented F + 39')
    revised = 'proj63_local_peer(' in s
    if revised:
        s = once(s, 'unsigned int state, bool *direct)',
                 'unsigned int state, bool *direct, unsigned int *path)')
        s = once(s, 'bool direct = false;', 'bool direct = false;\n\tunsigned int path = 0;')
        s = once(s, 'proj63_second_reader_first(sem, state, &direct);',
                 'proj63_second_reader_first(sem, state, &direct, &path);')
        s = once(s, 'proj63_parallel_readers(struct rw_semaphore *sem, unsigned int state)',
                 'proj63_parallel_readers(struct rw_semaphore *sem, unsigned int state, unsigned int path)')
        s = once(s, 'proj63_parallel_readers(sem, state)', 'proj63_parallel_readers(sem, state, path)')
        s = once(s, """		/* During switch-out, on_cpu may outlast rq->curr. */
		*direct = !proj63_local_peer(sem->read_progress->assist, b) ||
			  task_curr(a);""", '\t\t*direct = true;')
    start = s.index('static bool proj63_second_reader_first(')
    end = s.index('static bool proj63_parallel_readers(', start)
    tail = s.index('static int proj63_drain_readers(', end)
    direct, parallel = s[start:end], s[end:tail]
    direct = once(direct, '!test_tsk_need_resched(a))\n\t\t*direct = true;',
                  """!test_tsk_need_resched(a)) {
		unsigned int code = 2 | (p63_dispatch_bits(a) << 8);

		*direct = true;
		code |= p63_dispatch_bits(b) << 16;
		code |= !!proj63_assist_idle(sem->read_progress) << 26;
		p63_dispatch_event(&sem->rwbase, code);
	}""")
    y_check = '(!READ_ONCE(y->on_cpu) || test_tsk_need_resched(y))'
    if revised:
        direct = once(direct, '!test_tsk_need_resched(a)) {',
                      '!test_tsk_need_resched(a) &&\n'
                      '\t    (!proj63_local_peer(sem->read_progress->assist, b) || task_curr(a) ||\n'
                      '\t     (*path |= BIT(27), false))) {')
        first = parallel.index('(!READ_ONCE(y->on_cpu) || test_tsk_need_resched(y) ||')
        last = parallel.index(' &&\n\t\t\t   sched_task_on_rq(x)', first)
        old = parallel[first:last]
        y_check = once(old, '!task_curr(x))))', '!task_curr(x)) && (path |= BIT(28), true)))')
        parallel = once(parallel, old, y_check)
    parallel = once(parallel, 'bool eligible = false;',
                    'bool eligible = false;\n\tunsigned int why = 12;')
    # Preserve the original evaluation order and short circuiting.
    head, rest = parallel.split('\trcu_read_lock();')
    for i, term in enumerate((
            '!p || !p->assist', 'state != TASK_UNINTERRUPTIBLE',
            'atomic_read(&sem->rwbase.readers) != 2', '!smp_load_acquire(&a->ready)',
            '!rt_prio(READ_ONCE(current->prio))', 'READ_ONCE(current->policy) != SCHED_FIFO',
            'READ_ONCE(current->normal_prio) >= prio', 'READ_ONCE(current->prio) >= prio',
            'raw_smp_processor_id() == a->cpu'), 3):
        head = once(head, term, f'(({term}) && (why = {i}))')
    if head.count('\t\treturn false;') != 2:
        raise ValueError('dispatch preflight')
    head = head.replace('\t\treturn false;', '\t\tgoto declined;')
    body, finish = rest.split('\trcu_read_unlock();')
    for i, term in (
            (14, 'task_is_running(x)'), (15, 'task_is_running(y)'),
            (13, y_check),
            (16, 'sched_task_on_rq(x)'), (17, 'sched_task_on_rq(y)'),
            (18, 'task_cpu(x) != task_cpu(y)'), (19, 'task_cpu(x) != a->cpu'),
            (20, 'READ_ONCE(x->prio) > prio'), (21, 'READ_ONCE(y->prio) > prio'),
            (22, 'rt_mutex_owner(&slots[0].guard) == x'),
            (23, 'rt_mutex_owner(&slots[1].guard) == y'),
            (24, 'atomic_read(&sem->rwbase.readers) == 2')):
        body = once(body, term, f'(({term}) || (why = {i}, false))')
    body += """	if (!eligible && (why == 12 || why == 13)) {
		why |= p63_dispatch_bits(y) << 16;
		why |= p63_dispatch_bits(x) << 8;
	}
"""
    finish = once(finish, 'if (!eligible)\n\t\treturn false;',
                  'if (!eligible)\n\t\tgoto declined;')
    finish = once(finish, '\t__rt_mutex_unlock(join);\n\treturn true;',
                  """	__rt_mutex_unlock(join);
	p63_dispatch_event(&sem->rwbase, 1);
	return true;
declined:
	p63_dispatch_event(&sem->rwbase, why);
	return false;""")
    if revised:
        finish = once(finish, 'p63_dispatch_event(&sem->rwbase, 1);',
                      'p63_dispatch_event(&sem->rwbase, 1 | path);')
        finish = once(finish, 'p63_dispatch_event(&sem->rwbase, why);',
                      'p63_dispatch_event(&sem->rwbase, why | path);')
    files[name] = (s[:start] + HELPER + direct + head + '\trcu_read_lock();' +
                   body + '\trcu_read_unlock();' + finish + s[tail:]).encode()


def bench(source):
    hook = """
void p63_dispatch_event(struct rwbase_rt *rwb, unsigned int code);
void p63_dispatch_event(struct rwbase_rt *rwb, unsigned int code)
{
	struct record *r;

	if (rwb != &typed.backend.rwbase || current != workers[H].task)
		return;
	r = READ_ONCE(row);
	if (!r || (r->id != 17 && r->id != 20 && r->id != 26 && r->id != 27))
		return;
	if ((code & 255) == 2 || (code & 255) == 13) {
		code |= !!task_curr(workers[M0].task) << 24;
		code |= !!task_curr(workers[M1].task) << 25;
	}
	WRITE_ONCE(r->xprio, READ_ONCE(r->xprio) ? 255 : code);
}

"""
    anchor = b'static void high(void)\n'
    if b'p63_dispatch_event' in source:
        raise ValueError('dispatch probe already present')
    return once(source, anchor, hook.encode() + anchor)
