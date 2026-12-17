"""Diagnostic only. F + 39 + 45 + 46. Link late_check.c and pass p63.latecheck=1."""


def probe(files):
    name = 'kernel/locking/rwsem.c'
    s = files[name].decode()
    if 'p63_late_event' in s or 'proj63_assist_idle(' not in s:
        raise ValueError('late probe needs uninstrumented #39 and #46')

    def swap(old, new):
        nonlocal s
        if s.count(old) != 1:
            raise ValueError('late probe anchor: ' + old)
        s = s.replace(old, new)

    key = 'static inline bool proj63_assist_idle(struct proj63_rwsem_progress *p);'
    swap(key, key + '\nextern void p63_late_event(struct rw_semaphore *, unsigned int);')
    key = '\t\treturn proj63_recheck_reader(sem);'
    swap(key, '\t\tp63_late_event(sem, 0);\n' + key)
    key = '\tbool offer = false;\n'
    swap(key, key + '\n\tp63_late_event(sem, 1);\n')
    key = '\tpeer->join = &a->join[READ_ONCE(a->next)];'
    swap(key, '\tp63_late_event(sem, 2);\n' + key)
    key = '\tcomplete(&a->kick);\n}\n\nstatic noinline bool proj63_recheck_reader'
    swap(key, key.replace('\n}', '\n\tp63_late_event(sem, 3);\n}'))
    key = '\t\t__rt_mutex_unlock(peer.join);'
    swap(key, key + '\n\t\tp63_late_event(sem, 4);')
    key = '\tif (!offer)\n\t\treturn;'
    swap(key, '\tif (!offer) {\n\t\tp63_late_event(sem, 5);\n\t\treturn;\n\t}')
    key = '\t__up_read(sem);\n\trt_mutex_wake_up_q(&wqh);'
    swap(key, '\tp63_late_event(sem, 6);\n' + key)
    key = '\tjoin = &a->join[READ_ONCE(a->next)];'
    swap(key, '\tp63_late_event(sem, 7);\n' + key)
    files[name] = s.encode()
