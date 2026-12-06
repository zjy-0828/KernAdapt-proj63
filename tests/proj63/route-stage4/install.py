from pathlib import Path
import sys,subprocess,shutil,tempfile
r,src=map(Path,sys.argv[1:]);dest=src/'kernel/locking';d=r/'tests/proj63/route-stage4'
shutil.copyfile(d/'fixture.c',dest/'proj63_typed_function.c')
s=(r/'tests/proj63/route-mutex-action/fixture.c').read_text()
for a,b,n in [
 ('#include <linux/mutex.h>','#include <linux/proj63_thread_rwlock.h>',1),
 ('static DEFINE_MUTEX(subject);','static struct proj63_thread_rwlock subject;',1),
 ('mutex_lock(&subject);','proj63_thread_write_lock(&subject);',2),('mutex_unlock(&subject);','proj63_thread_write_unlock(&subject);',2),
 ('CONFIG_PROJ63_MUTEX_PI','CONFIG_PROJ63_RWLOCK_PI',1),('P63ACTION','P63T_ACTION',2),('P63WAITER','P63T_WAITER',1),
 ('for (i = 0; i < NR_TRIALS; i++)','proj63_thread_rwlock_init(&subject);\n\tfor (i = 0; i < NR_TRIALS; i++)',1),
 ('} while (owner_cpu_end - owner_cpu_start < OWNER_CPU_NS);','} while (ktime_get_ns() - held < OWNER_CPU_NS);',1)]:
 if s.count(a)!=n:raise ValueError((a,s.count(a),n))
 s=s.replace(a,b)
real_backend = '''static inline void *action_backend(void)
{
#ifdef CONFIG_PROJ63_RWLOCK_PI
 return &subject.backend.rwbase.rtmutex;
#else
 return &subject.backend.raw_lock;
#endif
}'''
a='static struct proj63_thread_rwlock subject;'
assert s.count(a)==1 and s.count('lock=%px owner=')==1 and s.count('&subject, owner_tid,')==1
s=s.replace(a,a+'\n'+real_backend).replace('lock=%px owner=','lock=%px backend=%px owner=').replace('&subject, owner_tid,','&subject, action_backend(), owner_tid,')
(dest/'proj63_typed_action.c').write_text(s)
with tempfile.TemporaryDirectory() as t:
 td=Path(t);(td/'kernel/locking').mkdir(parents=True);(td/'kernel/locking/Makefile').touch()
 subprocess.run([sys.executable,str(r/'tests/proj63/route-stage3/prepare-fixtures.py'),str(r),str(td)],check=True)
 shutil.copyfile(td/'kernel/locking/proj63_rwsem_fifo.c',dest/'proj63_rwsem_fifo.c')
with (dest/'Makefile').open('a') as f:f.write('\nobj-y += proj63_typed_function.o proj63_typed_action.o proj63_rwsem_fifo.o\n')
subprocess.run([sys.executable,str(r/'tests/proj63/route-rwlock/install.py'),str(r),str(src)],check=True)
