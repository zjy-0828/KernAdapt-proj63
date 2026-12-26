# SPDX-License-Identifier: GPL-2.0-only
"""Generate ONE common native/Q/scoped-GROUP acquisition fixture.

Use the six showcase scenes (1/2/3/11/12/18), historical selected long
workload per scene, plus separately #20 dual-reader interference.
No old service/assistance; common current boot policy; 1024+256 samples.
No timing distribution is a kernel functional proof.
"""
from pathlib import Path

p = Path(__file__).resolve().parents[1] / 'latency16' / 'bench.c'
s = p.read_text().replace('current->sched_info.run_delay', '0')

def edit(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)

edit('enum family { MU, SEM, RW, RT };', '''#ifdef CONFIG_PROJ63_GROUP_PI
#include <linux/proj63_group_thread_rwlock.h>
static struct ka_group scoped_group;
static struct ka_thread_rwlock scoped_thread;
static struct ka_reader scoped_holds[6];
#define ARM 4
#else
#define ARM 0
#endif
#define DIRECT_MASK (BIT(1)|BIT(2)|BIT(3)|BIT(11)|BIT(12)|BIT(18)|BIT(20))
#define RATE_OPS 100000U
#define RATE_WARM 1024U
#define RATE_REPS 3U
enum family { MU, SEM, RW, RT };''')
# Shared source for every arm. Native and Q use the original APIs; only
# explicit SEM and task-context RW adapters differ when GROUP is opted in.
for op in ('take', 'drop'):
    at = s.index('switch (k)', s.index('void ' + op + '('))
    if op == 'take':
        api = '''#ifdef CONFIG_PROJ63_GROUP_PI
        if (k == RW || k == SEM) {
                struct ka_reader *h = &scoped_holds[raw_smp_processor_id()];
                int ret;
                if (k == RW)
                        ret = read ? ka_thread_read(&scoped_thread, h) :
                                     ka_thread_write(&scoped_thread, false);
                else
                        ret = read ? ka_read(&scoped_group, h, false) :
                                     ka_write(&scoped_group, false);
                if (ret)
                        panic("P63 acquisition failed: %d", ret);
                return;
        }
#endif
        '''
    else:
        api = '''#ifdef CONFIG_PROJ63_GROUP_PI
        if (k == RW || k == SEM) {
                struct ka_reader *h = &scoped_holds[raw_smp_processor_id()];
                if (k == RW) {
                        if (read) ka_thread_read_end(&scoped_thread, h);
                        else ka_thread_write_end(&scoped_thread);
                } else {
                        if (read) ka_read_end(&scoped_group, h);
                        else ka_write_end(&scoped_group);
                }
                return;
        }
#endif
        '''
    s = s[:at] + api + s[at:]
edit('if (kind == MU)\n', '''#ifdef CONFIG_PROJ63_GROUP_PI
        if (kind == SEM)
                return (unsigned long)&scoped_group;
        if (kind == RW)
                return (unsigned long)&scoped_thread;
#endif
        if (kind == MU)
''')
edit('bool with_m = mode == INV || mode == INV2;',
     'bool with_m = mode == INV || mode == INV2 || id == 3;')
edit('for (stage = 0; stage < (mode == SOLO ? 1 : 2); stage++) {',
     'for (stage = 0; stage < 1; stage++) {')
edit('loops = mode == SOLO ? 0 : (stage ? long_work : short_work);',
     'loops = (id == 3 || id == 18) ? short_work : long_work;\n\t\t\tinterference = id == 3 ? 4000000 : 12000000;')
edit('BUG_ON(num_online_cpus() != 6 || n > 4096 || u > 20000 || warm > 256);', '''if (num_online_cpus() != 6 || n != 1024 || warm != 256 ||
            mask != DIRECT_MASK || short_work != 1600000 ||
            long_work != 4800000 || interference != 12000000)
                panic("P63 fixed direct protocol mismatch");
#ifdef CONFIG_PROJ63_GROUP_PI
        ka_group_init(&scoped_group);
        ka_thread_init(&scoped_thread);
#endif''')
# Record separate uncontended fixed-operation throughput. No throughput
# timestamps are used as lock acquisition waits. Same CPU and loop count.
edit('static int __init bench_init(void)', '''struct rate_result {
        unsigned int family, read, rep;
        u64 begin, end;
};
static struct rate_result rates[5 * RATE_REPS];
static void rates_run(void)
{
        unsigned int k, rd, rep, i, j = 0;
        if (set_cpus_allowed_ptr(current, cpumask_of(0)))
                panic("P63 throughput CPU affinity failed");
        for (k = MU; k <= RW; k++) {
                for (rd = 0; rd <= (k != MU); rd++) {
                        for (rep = 0; rep < RATE_REPS; rep++) {
                                struct rate_result *r = &rates[j++];
                                for (i = 0; i < RATE_WARM; i++) {
                                        take(k, rd, false);
                                        drop(k, rd, false);
                                }
                                r->family = k; r->read = rd; r->rep = rep;
                                r->begin = ktime_get_ns();
                                for (i = 0; i < RATE_OPS; i++) {
                                        take(k, rd, false);
                                        drop(k, rd, false);
                                }
                                r->end = ktime_get_ns();
                        }
                }
        }
        if (j != ARRAY_SIZE(rates))
                panic("P63 throughput population mismatch");
}

static int __init bench_init(void)''')
mark = '\tclocks(1);\n\tpr_info("P63DUMP'
assert s.count(mark) == 1
s = s[:s.index(mark)] + r'''
        rates_run();
        clocks(1);
        for (i = 0; i < count; i++) {
                struct record *r = &data[i];
                bool dual = r->id == 12 || r->id == 20;
                bool med = r->id == 1 || r->id == 3 || r->id == 11 || dual;
                bool extra = r->id == 2 || r->id == 3 || r->id == 18;
                bool chain = r->id == 3;
                if (!(r->got > r->attempt && r->l[0].held &&
                      r->l[0].held <= r->attempt && r->l[0].restored == 89 &&
                      r->hrestore == 19 &&
                      (chain ? r->lobj[0] != r->obj : r->lobj[0] == r->obj) &&
                      r->l[0].sum && r->hdone >= r->got &&
                      r->l[0].end <= r->l[0].released && r->hcpu == 3 &&
                      r->aftercpu == 3 && r->l[0].cpu == 1 &&
                      (!dual || (r->l[1].held && r->l[1].held <= r->attempt &&
                          r->l[1].restored == 89 && r->l[1].cpu == 2 &&
                          r->lobj[1] == r->obj && r->l[0].sum == r->l[1].sum &&
                          r->l[1].end <= r->l[1].released)) &&
                      (!med || r->mend[0] > r->mstart[0]) &&
                      (!(med && dual) || r->mend[1] > r->mstart[1]) &&
                      (extra ? (r->xtry && r->xtry <= r->attempt && r->xgot >= r->attempt &&
                          r->xdrop >= r->xgot && r->xcpu == 4 && r->xrestore == 79 &&
                          r->xobj == r->lobj[0] && r->xsum == r->l[0].sum) : !r->xdrop)))
                        panic("P63 direct evidence invariant failed id=%llu seq=%llu", r->id, r->seq);
                pr_info("P63WAIT %u %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu\n",
                        ARM, r->id, r->loops, r->seq,
                        r->attempt, r->got, r->got-r->attempt, r->hdone,
                        r->l[0].held, r->l[0].start, r->l[0].end,
                        r->l[0].released, r->l[0].boosted, r->l[0].restored, r->l[0].sum,
                        r->l[1].held, r->l[1].start, r->l[1].end,
                        r->l[1].released, r->l[1].boosted, r->l[1].restored, r->l[1].sum,
                        r->mstart[0], r->mend[0], r->mstart[1], r->mend[1]);
                pr_info("P63WORK %llu %llu %llu %llu %llu\n",
                        r->id, r->loops, r->seq, r->msum[0], r->msum[1]);
                pr_info("P63X %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu\n",
                        r->id, r->loops, r->seq, r->xtry, r->xgot, r->xdrop,
                        r->xcpu, r->xprio, r->xrestore, r->xsum, r->obj,
                        r->lobj[0], r->lobj[1], r->xobj, r->xpid);
        }
        for (i = 0; i < ARRAY_SIZE(rates); i++) {
                struct rate_result *r = &rates[i];
                pr_info("P63RATE %u %u %u %u %u %llu %llu\n", ARM,
                        r->family, r->read, r->rep, RATE_OPS, r->begin, r->end);
        }
        pr_info("P63LAT PASS\n");
        return 0;
}
late_initcall(bench_init);
'''
print(s)
