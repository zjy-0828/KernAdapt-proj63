"""Widen two scheduler windows in the #58 diagnostic kernel only."""


def probe(files):
    key='kernel/locking/rtmutex.c'
    s=files[key].decode()
    def after(anchor, extra):
        nonlocal s
        if s.count(anchor)!=1:
            raise ValueError('late-owner observation site: '+repr(anchor))
        s=s.replace(anchor, anchor+extra)

    after('#define PROJ63_LATE_OWNER\n',
          'extern void p63_owner_event(struct rt_mutex_base *, unsigned int);\n')
    after('\t\tif (late_once && (!owner || !owner_on_cpu(owner)))\n\t\t\tlate_once = false;\n',
          '\t\tif (late_once)\n\t\t\tp63_owner_event(lock, 0);\n')
    after('\t\t    READ_ONCE(owner->prio) > READ_ONCE(current->normal_prio))\n\t\t\tbreak;\n',
          '\t\tp63_owner_event(lock, 1);\n')
    after('if (READ_ONCE(owner->on_cpu)) {\n\t\t\tretry = true;\n',
          '\t\t\tp63_owner_event(lock, 2);\n')
    after('} while (--left && ((left & 7) || ktime_get_ns() < until));\n',
          '\tif (!retry)\n\t\tp63_owner_event(lock, 3);\n')
    files[key]=s.encode()
