"""Bound the startup of the frozen five-worker fairness fixture without changing a measured region."""
import hashlib
def replace(s,a,b,count=1):
    if s.count(a)!=count:
        raise RuntimeError("unexpected frozen source layout "+repr(a))
    return s.replace(a,b)
def prepare_fair_workers(s):
    # All five runnable spinning actors must exist before any of them can
    # occupy a CPU waiting for the last actor. Nothing after f->start changes.
    signature="static void launch(struct role *r, int id, int cpu, int fifo, int (*fn)(void *))"
    create=signature.replace("void launch", "struct task_struct *prepare_worker")
    s=replace(s,signature,create)
    s=replace(s,"wake_up_process(task);\n}", "return task;\n}\n\n"+signature+"\n{\n\twake_up_process(prepare_worker(r, id, cpu, fifo, fn));\n}")
    s=replace(s,"struct fair_case *f = &fair[num];","struct fair_case *f = &fair[num];\n\tstruct task_struct *workers[5];")
    s=replace(s,"launch(&fr[i],", "workers[i] = prepare_worker(&fr[i],")
    s=replace(s,"launch(&fw[i],", "workers[i + 2] = prepare_worker(&fw[i],")
    s=replace(s,"for (i = 0; i < 2; i++)\n\t\twait_for_completion(&fr[i].ready);","for (i = 0; i < ARRAY_SIZE(workers); i++)\n\t\twake_up_process(workers[i]);\n\tfor (i = 0; i < 2; i++)\n\t\twait_for_completion(&fr[i].ready);")
    return s

def bounded_setup(raw):
    if hashlib.sha256(raw).hexdigest() != "54e4e30d326fa31e30ae870053bc651b5dd9948da33678b9243c1587c10e3f5b":
        raise ValueError("unexpected original benchmark source")
    return prepare_fair_workers(raw.decode())
