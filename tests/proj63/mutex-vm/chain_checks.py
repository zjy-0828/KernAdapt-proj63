"""Verify two ordinary mutex wait edges and live priority restoration checkpoints."""

CASES = ("chain_release", "chain_cancel")
BASE = {"L2": 89, "L1": 79, "H": 19}
A, B = 3, 4


def check_chain(case, events, pi, row):
    """Require every synchronization/ownership observation, also in the OFF arm."""
    errors, tids, expected = [], {}, set()
    table = {(e["role"], e["name"]): e for e in events}
    row.update(lock_A=A, lock_B=B)
    for e in events:
        role = e["role"]
        if e["cpu"] != 1 or e["base"] != BASE.get(role) or e["tid"] <= 0:
            errors.append(f"{role}: CPU, base priority, or TID mismatch")
        if tids.setdefault(role, e["tid"]) != e["tid"]:
            errors.append(f"{role}: TID changed")
    if set(tids) != set(BASE) or len(set(tids.values())) != len(BASE):
        errors.append("expected three distinct actor TIDs")
        return errors
    if len(table) != len(events):
        errors.append("duplicate event")
    row.update({f"{role}_tid": tid for role, tid in tids.items()})

    def event(role, name, lock, eff, value=0):
        key = role, name
        expected.add(key)
        e = table[key]
        actual = e["lock_id"], e["eff"], e["value"]
        if actual != (lock, eff, value):
            errors.append(f"{role}.{name}: (lock, eff, value)={actual}, expected {(lock, eff, value)}")
        if name in ("first_donation", "full_chain", "after_cancel", "post_B_release", "after_A_unlock"):
            row[f"{role}_{name}_prio"] = e["eff"]
        return e["ns"]

    def ordered(*times):
        if any(left > right for left, right in zip(times, times[1:])):
            errors.append(f"checkpoint order mismatch: {times}")

    retry = case == "chain_retry"
    cancel = case == "chain_cancel" or retry
    l2, l1, h = BASE["L2"], BASE["L1"], BASE["H"]
    l2_first = l1 if pi else l2
    l2_full = h if pi else l2
    l1_full = h if pi else l1
    l1_final = l1 if cancel and not retry else l1_full
    state = 1 if cancel else 2
    try:
        held_b = event("L2", "held_B", B, l2)
        held_a = event("L1", "held_A", A, l1)
        attempt_b = event("L1", "attempt_B", B, l1, tids["L2"])
        blocked_b = event("L1", "blocked_B", B, l1, 2)
        single = event("L2", "first_donation", B, l2_first, tids["L1"])
        attempt_a = event("H", "attempt_A", A, h, tids["L1"])
        blocked_a = event("H", "blocked_A", A, h, state)
        chain_wait = event("L1", "chain_wait_B", B, l1_full, 2)
        full_a = event("L1", "full_chain", A, l1_full, tids["H"])
        full_b = event("L2", "full_chain", B, l2_full, tids["L1"])
        ordered(held_b, held_a, attempt_b, blocked_b, single, attempt_a,
                blocked_a, chain_wait, full_a, full_b)
        previous = full_b
        if cancel:
            signal = event("H", "signal", A, h, 10)
            interrupted = event("H", "interrupted", A, h, -4)
            waits = event("L1", "still_waiting_B", B, l1, 2)
            remain_a = event("L1", "after_cancel", A, l1, tids["H"])
            remain_b = event("L2", "after_cancel", B, l2_first, tids["L1"])
            ordered(previous, signal, interrupted, waits, remain_a, remain_b)
            previous = remain_b
        if retry:
            cleared = event("H", "signal_cleared", A, h)
            gate = event("H", "retry_gate", A, h, 2)
            attempt = event("H", "retry_attempt_A", A, h, tids["L1"])
            sleeps = event("H", "retry_blocked_A", A, h, 1)
            chain = event("L1", "retry_chain_wait_B", B, l1_full, 2)
            boosted_a = event("L1", "retry_full_chain", A, l1_full, tids["H"])
            boosted_b = event("L2", "retry_full_chain", B, l2_full, tids["L1"])
            ordered(interrupted, cleared, gate)
            ordered(previous, gate, attempt, sleeps, chain, boosted_a, boosted_b)
            previous = boosted_b
        before_b = event("L2", "before_B_unlock", B, l2_first if cancel and not retry else l2_full)
        after_b = event("L2", "after_B_unlock", B, l2)
        acquired_b = event("L1", "acquired_B", B, l1_final)
        ordered(previous, before_b, after_b)
        ordered(before_b, acquired_b)
        # L1 may preempt L2 inside unlock. Both returns precede the live snapshots.
        barrier = max(after_b, acquired_b)
        if not cancel or retry:
            still_waits = event("H", "still_waiting_A", A, h, state)
            ordered(barrier, still_waits)
            barrier = still_waits
        snap_l2 = event("L2", "post_B_release", B, l2, tids["L1"])
        snap_l1 = event("L1", "post_B_release", A, l1_final, 0 if cancel and not retry else tids["H"])
        dropped_b = event("L1", "after_B_unlock", B, l1_final)
        before_a = event("L1", "before_A_unlock", A, l1_final)
        after_a = event("L1", "after_A_unlock", A, l1)
        ordered(barrier, snap_l2, snap_l1, dropped_b, before_a, after_a)
        if not cancel or retry:
            acquired_a = event("H", "acquired_A", A, h, tids["H"] if retry else 0)
            ordered(before_a, acquired_a)
            if retry:
                ordered(acquired_a, event("H", "after_retry_unlock", A, h))
    except KeyError as exc:
        errors.append(f"missing required chain checkpoint {exc}")
    unexpected = table.keys() - expected
    if unexpected:
        errors.append(f"unexpected chain checkpoints {sorted(unexpected)}")
    return errors
