from pathlib import Path
import argparse,shutil
p=argparse.ArgumentParser();p.add_argument('repo',type=Path);p.add_argument('source',type=Path);a=p.parse_args()
r=a.repo;dest=a.source/'kernel/locking'
def save(name,file,pairs):
 s=(r/file).read_text()
 for x,y,n in pairs:
  if s.count(x)!=n:raise ValueError((file,x,s.count(x),n))
  s=s.replace(x,y)
 (dest/(name+'.c')).write_text(s)
 return name+'.o'
ops=[]
ops.append(save('proj63_rwsem_fifo','tests/proj63/route-observer/proj63_route_probe.c',[
 ('#include <linux/mutex.h>','#include <linux/rwsem.h>',1),
 ('static DEFINE_MUTEX(subject);','static DECLARE_RWSEM(subject);\nstatic bool high_is_reader;',1),
 ('mutex_lock(&subject);','down_write(&subject);',2),('mutex_unlock(&subject);','up_write(&subject);',2),
 ('request_ns = ktime_get_ns();','request_ns = ktime_get_ns();',1),
 ('down_write(&subject);\n\tacquired_ns','if (high_is_reader) down_read(&subject); else down_write(&subject);\n\tacquired_ns',1),
 ('acquired_ns = ktime_get_ns();\n\tup_write(&subject);','acquired_ns = ktime_get_ns();\n\tif (high_is_reader) up_read(&subject); else up_write(&subject);',1),
 ('init_completion(&held);','high_is_reader = !!(n & 1);\n\tinit_completion(&held);',1),('CONFIG_PROJ63_MUTEX_PI','CONFIG_PROJ63_RWSEM_PI',1),
 ('P63ROUTE trial=%d pi=%d low=','P63RW_FIFO trial=%d pi=%d sem=%px mode=%d low=',1),('n, IS_ENABLED(CONFIG_PROJ63_RWSEM_PI), oid, hid','n, IS_ENABLED(CONFIG_PROJ63_RWSEM_PI), &subject, high_is_reader, oid, hid',1),('P63ROUTE_DONE','P63RW_FIFO_DONE',1)]))
ops.append(save('proj63_rwsem_action','tests/proj63/route-mutex-action/fixture.c',[
 ('#include <linux/mutex.h>','#include <linux/rwsem.h>',1),
 ('static DEFINE_MUTEX(subject);','static DECLARE_RWSEM(subject);',1),
 ('mutex_lock(&subject);','down_write(&subject);',2),('mutex_unlock(&subject);','up_write(&subject);',2),
 ('CONFIG_PROJ63_MUTEX_PI','CONFIG_PROJ63_RWSEM_PI',1),('P63ACTION','P63RW_ACTION',2),('P63WAITER','P63RW_WAITER',1)]))
src=(r/'tests/proj63/auto-reader-vm/fixture.c').read_text()
s=src.replace('static bool cancel, enabled;', 'static bool cancel;')
i=s.index('static int __init choose(');j=s.index('#define REQUIRE',i)
s=s[:i]+'''static int started;

static struct task_struct *fixture_owner(struct rw_semaphore *s)
{
#ifdef CONFIG_PROJ63_RWSEM_PI
	if (atomic_read(&s->rwbase.readers) != WRITER_BIAS) return NULL;
	return (void *)((unsigned long)READ_ONCE(s->rwbase.rtmutex.owner) & ~1UL);
#else
	unsigned long owner = atomic_long_read(&s->owner);
	return owner & 1 ? NULL : (void *)(owner & ~3UL);
#endif
}

'''+s[j:]
s=s.replace('#include <linux/init.h>','#include <linux/init.h>\n#include <linux/moduleparam.h>').replace('o->blocker=READ_ONCE(p->blocker);','o->blocker=0;\n#ifdef CONFIG_DETECT_HUNG_TASK_BLOCKER\n\to->blocker=READ_ONCE(p->blocker);\n#endif')
s=s.replace('rwsem_owner(', 'fixture_owner(').replace('static int __init exercise(void)','static int exercise(const char *v, const struct kernel_param *kp)').replace('if(!enabled) return 0;','if (!sysfs_streq(v, "1") || xchg(&started, 1)) return -EINVAL;')
s=s.replace('late_initcall(exercise);','static const struct kernel_param_ops exercise_ops = { .set = exercise };\nmodule_param_cb(run, &exercise_ops, NULL, 0200);')
s=s.replace('affinity_restored=1\\n",debug_locks);','affinity_restored=1\\n",IS_ENABLED(CONFIG_LOCKDEP) && debug_locks);')
s=s.replace('#include <linux/wait.h>','#include <linux/wait.h>\n#include <linux/ktime.h>')
s=s.replace('struct sched_obs o[ACTORS],x={};','struct sched_obs o[ACTORS],x={};\n  unsigned long g0=0,g1=0;')
s=s.replace('if(selected) {\n\t\tfor(i=0;i<2;i++) {','if(selected) {\n    g0=(unsigned long)&sem.reader_pi[0].guard; g1=(unsigned long)&sem.reader_pi[1].guard;\n\t\tfor(i=0;i<2;i++) {')
s=s.replace('phase=%s addr=%lx read=%d','phase=%s addr=%lx ts_ns=%llu g0=%lx g1=%lx read=%d').replace('scenario,phase,(unsigned long)&sem,atomic_read(', 'scenario,phase,(unsigned long)&sem,ktime_get_ns(),g0,g1,atomic_read(')
(dest/'proj63_rwsem_readers.c').write_text(s);ops.append('proj63_rwsem_readers.o')
from bounded_workers import bounded_setup
(dest/'proj63_reader_perf.c').write_text(bounded_setup((r/'tests/proj63/auto-reader-perf-vm/fixture.c').read_bytes()));ops.append('proj63_reader_perf.o')
shutil.copyfile(r/'tests/proj63/route-stage3/cancel.c',dest/'proj63_rwsem_cancel.c');ops.append('proj63_rwsem_cancel.o')
mf=dest/'Makefile'
rows=mf.read_text().splitlines()
rows=[row for row in rows if not row.startswith('obj-y += proj63_rwsem_fifo.o')]
mf.write_text('\n'.join(rows)+'\nobj-y += '+' '.join(ops)+'\n')
