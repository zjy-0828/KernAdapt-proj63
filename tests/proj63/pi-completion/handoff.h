/* One producer (H) and one consumer (L). Generations cannot wrap in a run.
 * Cancellation after submission drains the same generation before reuse.
 * The semaphore is posted only if L registered a waiter. */
struct handoff {
    _Atomic unsigned state;
    sem_t ready;
};
enum handoff_phase { OPEN, ARMED, DONE, DRAINED };
static struct handoff ack;
static bool conditional_ack;

static bool ack_begin(unsigned id, unsigned previous)
{
    unsigned expected = previous ? previous * 4 + DRAINED : 0;
    return atomic_compare_exchange_strong(&ack.state, &expected, id * 4 + OPEN);
}
static bool ack_finish(unsigned id)
{
    unsigned expected = id * 4 + OPEN;
    if (atomic_compare_exchange_strong(&ack.state, &expected, id * 4 + DONE))
        return true;
    expected = id * 4 + ARMED;
    if (!atomic_compare_exchange_strong(&ack.state, &expected, id * 4 + DONE))
        return false;
    signal_sem(&ack.ready);
    return true;
}
static bool ack_drain(unsigned id)
{
    unsigned expected = id * 4 + OPEN;
    if (atomic_compare_exchange_strong(&ack.state, &expected, id * 4 + ARMED))
        wait_sem(&ack.ready);
    expected = id * 4 + DONE;
    return atomic_compare_exchange_strong(&ack.state, &expected, id * 4 + DRAINED);
}
