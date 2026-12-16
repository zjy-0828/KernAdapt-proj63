"""Guest-only scheduling points for the two physical reader count changes."""


def probe(files, numbers):
    source = 'kernel/locking/rwbase_rt.c'
    text = files[source]
    direct, hint = '41' in numbers, '42' in numbers
    if not (direct or hint):
        raise ValueError('no count changes')

    def swap(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise ValueError(f'count event anchor {old!r}')
        text = text.replace(old, new)

    key = b'#define rwbase_grant_deadline(rwb, deadline)'
    rw = 'kernel/locking/rwsem.c'
    if files[rw].count(key) != 1:
        raise ValueError('count prototype')
    files[rw] = files[rw].replace(key, b'extern void p63_count_event(struct rwbase_rt *, unsigned int);\n'+key)
    if direct:
        key = b'\tif (!private_fast && state == TASK_UNINTERRUPTIBLE &&\n'
        swap(key, b'\tp63_count_event(rwb, 0);\n'+key)
        key = b'\t\t\tif (atomic_cmpxchg_acquire(&rwb->readers, 0, WRITER_BIAS) == 0)\n'
        swap(key + b'\t\t\t\treturn 0;', key[:-1] + b' {\n\t\t\t\tp63_count_event(rwb, 1);\n\t\t\t\treturn 0;\n\t\t\t}')
        key = (b'\tif (atomic_read(&rwb->readers) != 0) {\n'
               b'\t\traw_spin_unlock_irq(&rtm->wait_lock);\n\t\treturn;\n\t}\n')
        swap(key, key+b'\tp63_count_event(rwb, 6);\n')
    if hint:
        key = b'\tif (proj63_progress(rwb))\n\t\tWRITE_ONCE(proj63_progress(rwb)->sleeping_for_count, true);'
        swap(key, b'\tif (proj63_progress(rwb)) {\n\t\tp63_count_event(rwb, 2);\n'
                  b'\t\tWRITE_ONCE(proj63_progress(rwb)->sleeping_for_count, true);\n\t}')
        key = b'\trwbase_set_and_save_current_state(state);\n\ttrace_contention_begin(rwb, LCB_F_RT | LCB_F_WRITE);'
        swap(key, key+b'\n#ifdef rwbase_grant_deadline\n\tp63_count_event(rwb, 3);\n#endif')
        key = b'\t\tif (p && !READ_ONCE(p->sleeping_for_count))'
        swap(key+b'\n\t\t\treturn;', key+b' {\n\t\t\tp63_count_event(rwb, 4);\n\t\t\treturn;\n\t\t}\n\t\tif (p)\n\t\t\tp63_count_event(rwb, 5);')
    files[source] = text
