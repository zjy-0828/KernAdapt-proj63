"""Diagnostic only. Split real writer waits without modifying timing guests."""
from pathlib import Path
import sys


def change(s,before,after):
    if s.count(before) != 1:
        raise ValueError('writer diagnostic anchor '+before)
    return s.replace(before,after)


def probe(files):
    rw='kernel/locking/rwsem.c'
    base='kernel/locking/rwbase_rt.c'
    s=files[rw].decode()
    tag='#define PROJ63_RWSEM_LOCAL_PI'
    s=change(s,tag,tag+'''
extern void p63_writer_event(unsigned int phase, unsigned int value);''')
    tag='second = atomic64_read_acquire(&p->spare_expires);'
    s=change(s,tag,tag+'''
	p63_writer_event(0, behind | (!!first << 1) | (!!second << 2));''')
    tag='if (!behind)\n\t\treturn NULL;'
    s=change(s,tag,'''p63_writer_event(1, 0);
	'''+tag)
    tag='atomic64_set_release(proj63_expiry(p, slot), ktime_get_ns() + 2000000ULL);'
    s=change(s,tag,tag+'''
	p63_writer_event(2, slot == a ? 1 : 2);''')
    tag='struct rt_mutex_base *slot = proj63_writer_enter(sem);'
    s=change(s,tag,tag+'''

	p63_writer_event(3, 0);''')
    tag='if (slot) {\n\t\tatomic64_set_release(proj63_expiry'
    s=change(s,tag,'''p63_writer_event(5, 0);
	'''+tag)
    files[rw]=s.encode()
    tag='if (rwbase_rtmutex_lock_state(rtm, state))\n\t\treturn -EINTR;'
    files[base]=change(files[base].decode(),tag,tag+'''
#ifdef rwbase_take_empty
	p63_writer_event(4, READ_ONCE(current->prio));
#endif''').encode()


def fair(s):
    tag='static struct fair_worker team[FAIR_WORKERS];'
    s=change(s,tag,tag+'''

struct writer_watch {
	u64 stamp[6], attempt, got;
	unsigned int value[6];
};
struct writer_attempts {
	struct writer_watch now, longest;
	unsigned int requests, far[4], missing;
};
static struct writer_attempts watched[FAIR_WORKERS] ____cacheline_aligned;

static bool observed(struct fair_worker *w)
{
	return tiers_enabled && (w->cpu == 1 || w->cpu == 5);
}

void p63_writer_event(unsigned int phase, unsigned int value);
void p63_writer_event(unsigned int phase, unsigned int value)
{
	int cpu = raw_smp_processor_id();
	struct writer_watch *v;

	if (!tiers_enabled || (cpu != 1 && cpu != 5) ||
	    current != READ_ONCE(team[cpu-1].task))
		return;
	v = &watched[cpu-1].now;
	v->stamp[phase] = ktime_get_ns();
	v->value[phase] = value;
}

static void save_watch(struct fair_worker *w, u64 at, u64 got)
{
	struct writer_attempts *p = &watched[w->cpu-1];
	struct writer_watch *v = &p->now;
	u64 *s = v->stamp;

	v->attempt = at;
	v->got = got;
	p->requests++;
	if (!s[0] || !s[1] || !s[3] || !s[4] || !s[5] ||
	    !((at <= s[0]) && (s[0] <= s[1]) && (s[1] <= s[3]) &&
	      (s[3] <= s[4]) && (s[4] <= s[5]) && (s[5] <= got)))
		p->missing++;
	if (got - at > p->longest.got - p->longest.attempt)
		p->longest = *v;
	p->far[0] += s[1] - s[0] > 5000000;
	p->far[1] += s[3] - s[1] > 5000000;
	p->far[2] += s[4] - s[3] > 5000000;
	p->far[3] += s[5] - s[4] > 5000000;
	*v = (struct writer_watch){};
}

static void report_watch(const char *label, int readers, int cpu)
{
	struct writer_attempts *p = &watched[cpu-1];
	struct writer_watch *v = &p->longest;
	u64 *s = v->stamp;

	pr_info("P63WATCH lock=%s readers=%d cpu=%d n=%u missing=%u hint=%u slot=%u gate_prio=%u far=%u,%u,%u,%u ns=%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu\\n",
		label, readers, cpu, p->requests, p->missing, v->value[0],
		v->value[2], v->value[4], p->far[0], p->far[1], p->far[2],
		p->far[3], v->attempt, s[0], s[1], s[2], s[3], s[4], s[5], v->got);
	*p = (struct writer_attempts){};
}
''')
    tag='got = ktime_get_ns();'
    # Record only at the end, outside both hold and request.
    tag='wait = got - attempt;'
    s=change(s,tag,tag+'''
		if (observed(w))
			save_watch(w, attempt, got);''')
    tag='tiers_report(name, readers, loaded, restored);'
    return change(s,tag,tag+'''
		report_watch(name, readers, 1);
		report_watch(name, readers, 5);''')


if __name__=='__main__':
    sys.stdout.write(fair(Path(__file__).with_name('fair.c').read_text()))
