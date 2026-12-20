/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _LINUX_PROJ63_THREAD_RWLOCK_READER_OPS_H
#define _LINUX_PROJ63_THREAD_RWLOCK_READER_OPS_H

/* AI-assisted optional operations. Same context/lifetime rules as the parent.
 * Successful try-read is anonymous, and still prevents exclusive entry.
 * Release all successes using the parent read/write unlock operations.
 */
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/sched/signal.h>

#ifndef CONFIG_PREEMPT_RT
static inline bool
proj63_thread_reader_read_trylock(struct proj63_thread_rwlock_reader *lock)
{
	might_sleep();
#ifdef CONFIG_PROJ63_RWLOCK_PI
	return down_read_trylock(&lock->backend);
#else
	return read_trylock(&lock->backend);
#endif
}

static inline bool
proj63_thread_reader_write_trylock(struct proj63_thread_rwlock_reader *lock)
{
	might_sleep();
#ifdef CONFIG_PROJ63_RWLOCK_PI
	return down_write_trylock(&lock->backend);
#else
	return write_trylock(&lock->backend);
#endif
}

/*
 * Zero transfers ownership, -EINTR leaves no lock to release. An acquisition
 * that wins the race with a fatal signal remains a success. The native arm
 * retries from sleepable context without joining the uninterruptible spin
 * queue. A tick can elapse after release. No fairness or PI in that arm.
 */
static inline int __must_check
proj63_thread_reader_write_lock_killable(struct proj63_thread_rwlock_reader *lock)
{
	might_sleep();
#ifdef CONFIG_PROJ63_RWLOCK_PI
	return down_write_killable(&lock->backend);
#else
	while (!write_trylock(&lock->backend)) {
		if (fatal_signal_pending(current))
			return -EINTR;
		schedule_timeout_killable(1);
	}
	return 0;
#endif
}
#endif
#endif
