"""Diagnostic grant events for P and #37. No changes to timing builds.

The callback must be atomic, including under wait_lock. After gate unlock
the rwb argument is an opaque identity only. Never follow that pointer.
"""


def _replace(source, tag, replacement):
    if source.count(tag) != 1:
        raise ValueError(f"grant probe requires one occurrence of {tag!r}")
    return source.replace(tag, replacement)


def probe(files):
    """Transform candidate.py's byte buffers only after all anchors match."""
    rw = "kernel/locking/rwsem.c"
    rb = "kernel/locking/rwbase_rt.c"
    sem, base = files[rw], files[rb]
    if b"p63_grant_event" in sem or b"p63_grant_event" in base:
        raise ValueError("grant probe already installed")

    tag = b"#ifdef CONFIG_PROJ63_RWSEM_PI\nstatic struct proj63_rwsem_progress *proj63_progress("
    sem = _replace(sem, tag, tag.replace(
        b"\nstatic", b"\nextern void p63_grant_event(struct rwbase_rt *rwb, unsigned int phase);\n\nstatic"))
    tag = b"\t\tatomic_sub(expired, &rwb->readers);\n"
    sem = _replace(sem, tag, tag + b"\t\tp63_grant_event(rwb, 3);\n")

    # An issued credit need not insert a fresh wake_q node. An earlier
    # writer can still hold the same task on its pending queue.
    tag = b"\t\twake_q_add(wake_q, r->task);\n"
    sem = _replace(sem, tag, tag + b"\t\tp63_grant_event(rwb, 4);\n")

    # rwbase_rt.c is also included outside the rwsem translation unit.
    guard = b"#if defined(CONFIG_PROJ63_RWSEM_PI) && defined(rwbase_grant_readers)\n"
    tag = b"\tDEFINE_WAKE_Q(read_wake);\n"
    base = _replace(base, tag, tag + guard + b"\tbool p63_grant_pending;\n#endif\n")
    # Match only the path containing the flush, never #37's empty fallback.
    split = b"\tif (!wake_q_empty(&read_wake)) {\n" in base
    indent = b"\t\t" if split else b"\t"
    middle = b"" if split else b"#ifdef rwbase_grant_readers\n"
    unlock = (indent + b"raw_spin_unlock_irqrestore(&rtm->wait_lock, flags);\n" +
              indent + b"rwbase_rtmutex_unlock(rtm);\n")
    flush = indent + b"wake_up_q(&read_wake);\n"

    def event(phase):
        snapshot = indent + b"p63_grant_pending = !wake_q_empty(&read_wake);\n" if phase == 0 else b""
        return (guard + snapshot + indent + b"if (p63_grant_pending)\n" +
                indent + b"\tp63_grant_event(rwb, %d);\n#endif\n" % phase)

    base = _replace(base, unlock + middle + flush,
                    event(0) + unlock + middle + event(1) + flush + event(2))
    files[rw], files[rb] = sem, base
