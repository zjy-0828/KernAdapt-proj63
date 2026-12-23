#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Create a disposable #12 same-boot diagnostic from the existing stage3 sources.
Local Codex-assisted adaptation. Does not build, patch a kernel or start KVM.
"""
import ast
import difflib
import hashlib
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
S = HERE.parents[1]
T = S/'repo/tests/proj63/stage3'


def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('anchor changed: '+old[:80])
    return source.replace(old,new)


def ops(text):
    # Retain the original assertions and record actual results for offline checks.
    text=once(text,'\tint rc;', '\tint rc, read_try, write_try, hi_base, hi_final, hi_blocked;')
    text=once(text, '''\tKA_VERIFY(current->prio == 19);
\tif (o->write)
\t\tKA_VERIFY(!proj63_thread_reader_read_trylock(o->lock));
\tKA_VERIFY(!proj63_thread_reader_write_trylock(o->lock));''', '''\to->hi_base = current->prio;
\tKA_VERIFY(o->hi_base == 19);
\to->read_try = -1;
\tif (o->write) {
\t\to->read_try = proj63_thread_reader_read_trylock(o->lock);
\t\tKA_VERIFY(!o->read_try);
\t}
\to->write_try = proj63_thread_reader_write_trylock(o->lock);
\tKA_VERIFY(!o->write_try);''')
    text=once(text,'\tcomplete(&o->done);','''\to->hi_final = current->prio;
\to->hi_blocked = !!current->pi_blocked_on;
\tcomplete(&o->done);''')
    text=once(text,'\t\tu64 t0, ns;', '''\t\tu64 t0, ns, observed;
\t\tint base, restored, held_try, read_ok, write_ok, write_rc;
\t\tconst char *kind;
\t\tvoid *target;
\t\tint owner, top;''')
    text=once(text,'\t\thi = ka_ops_spawn(&o, 2);','''\t\tbase = READ_ONCE(lo->prio);
\t\tKA_VERIFY(base == 89);
\t\thi = ka_ops_spawn(&o, 2);''')
    text=once(text, '\t\tboosted = READ_ONCE(lo->prio);', '''\t\tobserved = ktime_get_ns();
#ifdef KA12_READER
\t\tkind = i ? "gate" : "guard";
\t\ttarget = wait.target;
\t\towner = wait.owner;
\t\ttop = wait.top;
#else
\t\tkind = "retry";
\t\ttarget = lock;
\t\towner = top = 0;
#endif
\t\tboosted = READ_ONCE(lo->prio);''')
    text=once(text, '''\t\tKA_VERIFY(o.rc == -EINTR && READ_ONCE(lo->prio) == 89);
\t\tKA_VERIFY(!proj63_thread_reader_write_trylock(lock));''', '''\t\trestored = READ_ONCE(lo->prio);
\t\tKA_VERIFY(o.rc == -EINTR && restored == 89);
\t\theld_try = proj63_thread_reader_write_trylock(lock);
\t\tKA_VERIFY(!held_try);''')
    for which in ('read','write'):
        expr=f'proj63_thread_reader_{which}_trylock(lock)'
        text=once(text, f'KA_VERIFY({expr});', f'{which}_ok = {expr};\n\t\tKA_VERIFY({which}_ok);')
    text=once(text,'KA_VERIFY(!proj63_thread_reader_write_lock_killable(lock));',
              'write_rc = proj63_thread_reader_write_lock_killable(lock);\n\t\tKA_VERIFY(!write_rc);')
    text=once(text,'prio=89,%d,89 rc=%d ns=%llu retry=1 clean=1\\n",\n\t\t\tlock, i, lpid, hpid, boosted, o.rc, ns);',
              r'''prio=%d,%d,%d rc=%d ns=%llu retry=1 clean=1 "
			"kind=%s target=%px owner=%d top=%d high=%d,%d blocked=%d "
			"tries=%d,%d,%d,%d,%d kill_ok=%d observed=%llu signal=%llu\n",
			lock, i, lpid, hpid, base, boosted, restored, o.rc, ns,
			kind, target, owner, top, o.hi_base, o.hi_final, o.hi_blocked,
			o.read_try, o.write_try, held_try, read_ok, write_ok,
			write_rc, observed, t0);''')
    return text


def supplement(patch, implementation, header):
    # Adapt ops-build.sh. Keep the first ctl(80) already present in attach().
    # The second ctl(80) is a separate post-operation observation.
    head, rest=patch.split('diff --git a/fs/udf/ka_diag.h',1)
    hunk, body=rest.split('diff --git a/fs/udf/ka_diag.c',1)
    def parse(text):
        prefix, data=text.split('@@ -0,0 +1,')
        size, rows=data.split(' @@\n',1)
        if len(rows.splitlines())!=int(size):
            raise ValueError('changed hunk')
        return prefix,rows
    def emit(prefix,rows):
        return prefix+f'@@ -0,0 +1,{len(rows.splitlines())} @@\n'+rows
    def added(text):
        return ''.join('+'+v+'\n' for v in text.splitlines())
    start,hrows=parse(hunk)
    hrows=once(hrows,'+\tstruct ka12_test run;','+\tstruct ka12_test run;\n+\tbool ops_pending;')
    begin,crows=parse(body)
    crows=once(crows,'+long ka12_control(',added(implementation)+'+\n+long ka12_control(')
    crows=once(crows,'+\tret = command(sb, op);',added(r'''	if (op == 90 && !t->mode && !sbi->ka12.ops_pending) {
		ret = ka_ops_test(sbi);
		if (!ret)
			sbi->ka12.ops_pending = true;
	} else if (op == 80 && sbi->ka12.ops_pending) {
		KA_VERIFY(!t->mode && clean(sbi) && debug_locks);
		sbi->ka12.ops_pending = false;
		pr_info("KA_OPS_STAT arm=%s k=%px reads=%d writes=%d clean=1 debug=%d\n",
			KA12_ARM, &sbi->s_cred_lock, atomic_read(&sbi->ka12.reads),
			atomic_read(&sbi->ka12.writes), READ_ONCE(debug_locks));
		ret = 0;
	} else {
		ret = command(sb, op);
	}''').rstrip('\n'))
    name='include/linux/proj63_thread_rwlock_reader_ops.h'
    new=f'diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n'
    return (head+'diff --git a/fs/udf/ka_diag.h'+emit(start,hrows)+
            'diff --git a/fs/udf/ka_diag.c'+emit(begin,crows)+emit(new,added(header)))


DUMP = r'''/* Read the full kernel ring from the oldest entry to EAGAIN, including
 * user-facility PID 1 records. Preserve unmodified bytes on a separate port.
 * No output is sent to /dev/kmsg while it is being drained. */
static void dump_log(void)
{
	static char buf[65536];
	unsigned long long next = 0, total = 0, got;
	unsigned int pri, warnings = 0;
	int fd = -1, port = -1, attempt;
	ssize_t n, m, pos;

	fd = open("/dev/kmsg", O_RDONLY | O_NONBLOCK);
	if (fd < 0)
		goto error;
	/* The blk device and the serial adapter share virtio index space. */
	for (attempt = 0; port < 0 && attempt < 100; attempt++) {
		port = open("/dev/vport1p1", O_WRONLY);
		if (port < 0 && errno == ENOENT)
			port = open("/dev/vport0p1", O_WRONLY);
		if (port < 0 && errno == ENOENT)
			usleep(10000);
		else
			break;
	}
	if (port < 0)
		goto error;
	for (;;) {
		n = read(fd, buf, sizeof(buf)-1);
		if (n < 0 && errno == EINTR)
			continue;
		if (n < 0 && errno == EAGAIN)
			break;
		if (n <= 0)
			goto error;
		for (pos = 0; pos < n; pos += m) {
			m = write(port, buf + pos, n - pos);
			if (m < 0 && errno == EINTR)
				m = 0;
			else if (m <= 0)
				goto error;
		}
		buf[n] = 0;
		if (sscanf(buf, "%u,%llu,", &pri, &got) != 2 || got != next)
			goto error;
		if (pri <= 4)
			warnings++;
		total += n;
		next++;
	}
	if (close(port) || close(fd))
		goto error;
	usleep(50000);
	dprintf(STDERR_FILENO, "KA_KMSG records=%llu bytes=%llu warnings=%u\n",
		next, total, warnings);
	return;
error:
	dprintf(STDERR_FILENO, "KA_KMSG_ERROR errno=%d records=%llu bytes=%llu\n",
		errno, next, total);
}

'''


def generate(dst):
    dst.mkdir(parents=True,exist_ok=False)
    orig=dst/'original'
    orig.mkdir()
    for name in ('ops.h','udf-ops.c','udf-init.c','udf-diag.patch','udf.patch','ops-build.sh','ops.py',
                 'stage.sh','debug.config','guest.py','udf-check.py'):
        shutil.copyfile(T/name,orig/name)
    shutil.copyfile(T.parent/'latency16/boot.py',dst/'boot.py')
    shutil.copyfile(orig/'debug.config',dst/'debug.config')
    shutil.copyfile(orig/'udf-check.py',dst/'udf_check.py')
    shutil.copyfile(HERE/'drive.py',dst/'drive.py')
    shutil.copyfile(HERE/'compose2.py',dst/'compose.py')
    shutil.copyfile(HERE/'build2.sh',dst/'build.sh')
    def src(name):
        return (orig/name).read_text()
    def emit(name,text,reference=None):
        (dst/name).write_text(text)
        if reference:
            changes=difflib.unified_diff(src(reference).splitlines(True),text.splitlines(True),
                                       fromfile='original/'+reference,tofile=name)
            (dst/(name+'.diff')).write_text(''.join(changes))
    implementation=ops(src('udf-ops.c'))
    emit('udf-ops.c',implementation,'udf-ops.c')
    emit('supplement.patch',supplement(src('udf-diag.patch'),implementation,src('ops.h')),'udf-diag.patch')
    init=once(src('udf-init.c'),'\tattach(A);','\tattach(A);\n\tREQ(!ctl(90));\n\tREQ(!ctl(80));')
    init=once(init,'static _Noreturn void stop(void)',DUMP+'static _Noreturn void stop(void)')
    init=once(init,'\tdprintf(STDERR_FILENO, "KA_GUEST_DONE', '\tdump_log();\n\tdprintf(STDERR_FILENO, "KA_GUEST_DONE')
    emit('init.c',init,'udf-init.c')
    stage=once(src('stage.sh'),'cd "$t/../../.."','cd "$S/repo"')
    stage=once(stage,'  kcfg -e MULTIUSER',
               '  kcfg -e NET -d NETDEVICES -d SCHED_MC_PRIO -d X86_AMD_PSTATE -e VIRTIO_CONSOLE\n  kcfg -e MULTIUSER')
    emit('stage.sh',stage,'stage.sh')
    guest=src('guest.py').split('if __name__')[0]
    guest=once(guest,'sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "latency16"))',
               'sys.path.insert(0, str(Path(__file__).resolve().parent))')
    guest=once(guest,'required, timeout):','required, timeout, media):')
    guest=once(guest,'"-kernel", str(bz)', '''"-drive", "if=none,id=udfdisk,file=" + str(media) + ",readonly=on,format=raw",
           "-device", "virtio-blk-pci,drive=udfdisk",
           "-device", "virtio-serial-pci,id=kalog",
           "-chardev", "file,id=kmsg,path=kmsg.raw",
           "-device", "virtserialport,bus=kalog.0,nr=1,chardev=kmsg,name=ka.kmsg",
           "-kernel", str(bz)''')
    guest=once(guest,'panic=-1 nokaslr ','panic=-1 printk.devkmsg=on ')
    guest=once(guest,'kernel=digest(bz)','media=digest(media), kernel=digest(bz)')
    guest=once(guest,'if b"KA_GUEST_DONE" in (out/"serial.log").read_bytes()[-512:]:',
               'if re.search(rb"(?m)^KA_GUEST_DONE\\r?\\n", (out/"serial.log").read_bytes()[-512:]):')
    guest=once(guest,'threads = {r[','''devices = q.call("query-block")
                if len(devices)!=1 or devices[0]["device"]!="udfdisk" or not devices[0]["inserted"]["ro"]:
                    raise RuntimeError(devices)
                threads = {r[''')
    emit('guest.py',guest,'guest.py')
    # Reuse only the independent QMP reader, with the local media path.
    replay=(HERE.parent/'replay42.py').read_text()
    funcs={f.name:ast.get_source_segment(replay,f) for f in ast.parse(replay).body if isinstance(f,ast.FunctionDef)}
    emit('monitor.py', '# SPDX-License-Identifier: MIT\nfrom pathlib import Path\n'
         +'MEDIA=Path(__file__).resolve().parents[4]/"results/stage3.udf"\n\n'+funcs['ck']+'\n\n'+funcs['qmp']+'\n')
    for file in dst.glob('*.py'):
        ast.parse(file.read_text())
    files=[p for p in dst.rglob('*') if p.is_file()]
    (dst/'sources.sha256').write_text(''.join(
        f'{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(dst)}\n' for f in sorted(files)))


if __name__=='__main__':
    dest=Path(sys.argv[1]).resolve()
    if HERE not in dest.parents:
        raise SystemExit('choose a new directory below team1/full')
    generate(dest)
