"""Notification-path observations, only for guest diagnostics."""


def probe(files, async_call):
    name='kernel/locking/rwsem.c'
    s=files[name].decode()
    def change(old, new):
        nonlocal s
        if s.count(old)!=1:
            raise ValueError('notification observer site '+repr(old))
        s=s.replace(old,new)
    decl='extern bool p63_notify_event(void *, unsigned int);\n'
    if async_call:
        where='static void proj63_service_kick(void *arg)'
        change(where,decl+where)
        where='\tcomplete(&a->kick);\n}\n\nstatic void proj63_notify_service'
        change(where,'\tp63_notify_event(a, 1);\n'+where)
        where='int ret = smp_call_function_single_async(a->cpu, &a->notify);'
        change(where,'int ret = p63_notify_event(a, 0) ? -ENXIO :\n'
                     '\t\t\tsmp_call_function_single_async(a->cpu, &a->notify);')
        where='\tcomplete(&a->kick);\n}\n\nstatic int proj63_assist_main'
        change(where,'\tp63_notify_event(a, 2);\n'+where)
    else:
        where='static int proj63_assist_main(void *arg)'
        change(where,decl+where)
        where='\t\trcuwait_wait_event(&a->kick,'
        change(where,'\t\tp63_notify_event(a, 0);\n'+where)
        where='\tsmp_store_release(&a->job, &slots[1].guard);\n\trcuwait_wake_up(&a->kick);'
        change(where,where+'\n\tp63_notify_event(a, rcuwait_active(&a->kick) ? 2 : 1);')
    files[name]=s.encode()
