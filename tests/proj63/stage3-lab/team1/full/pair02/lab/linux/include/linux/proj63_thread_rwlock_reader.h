/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _LINUX_PROJ63_THREAD_RWLOCK_READER_H
#define _LINUX_PROJ63_THREAD_RWLOCK_READER_H

#include <linux/kernel.h>
#include <linux/rwsem.h>
#include <linux/spinlock.h>

#ifndef CONFIG_PREEMPT_RT
/*
 * A separate explicitly migrated type. Every user of an instance must
 * use this interface in sleepable task context. Keep critical sections
 * bounded and non-sleeping for the native spin control. No recursive or
 * nested acquisition, IRQ/BH variants, non-owner release, mixed backend
 * access or live reinitialization. The embedded bank follows the lifetime
 * of this lock; never copy a live instance.
 *
 * RWLOCK_PI=n: native spin backend. RWLOCK_PI=y: ordinary rwsem backend
 * with writer PI and identical progress selection in both reader arms.
 * RWLOCK_READER_PI=y adds the proven two-slot sequential reader guards;
 * overflow or registration overlapping gate closure may remain anonymous.
 */
struct proj63_thread_rwlock_reader {
#ifdef CONFIG_PROJ63_RWLOCK_PI
	struct rw_semaphore backend;
	struct proj63_rwsem_reader_bank bank;
#else
	rwlock_t backend;
#endif
};

#if defined(CONFIG_PROJ63_RWLOCK_READER_PI) && defined(CONFIG_SMP)
#define PROJ63_GUARD_ASSIST_AVAILABLE 1
#define PROJ63_GUARD_LOCAL_AVAILABLE 1
/*
 * OPTIONAL service for a single initialized, explicitly migrated lock.
 * A FIFO-50 service may share an online CPU with the second reader.
 * Reserve its RT budget and keep the CPU online. Start before publication.
 * Stop after external quiescence and before freeing the lock. Neither call
 * may overlap users or another lifecycle operation. Both calls may sleep.
 */
int proj63_guard_assist_start(struct proj63_thread_rwlock_reader *lock,
			      unsigned int cpu);
u64 proj63_guard_assist_stop(struct proj63_thread_rwlock_reader *lock);
#endif

/* The selected and anonymous sleeping arms share the same progress policy. */
#ifdef CONFIG_PROJ63_RWLOCK_PI
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
#define proj63_thread_rwlock_reader_init(lock) do { \
	struct proj63_thread_rwlock_reader *__tr = (lock); \
	init_rwsem_reader_pi(&__tr->backend, &__tr->bank); \
} while (0)
#else
#define proj63_thread_rwlock_reader_init(lock) do { \
	struct proj63_thread_rwlock_reader *__tr = (lock); \
	proj63_init_rwsem_progress_only(&__tr->backend, &__tr->bank.progress); \
} while (0)
#endif
#else
#define proj63_thread_rwlock_reader_init(lock) do { \
	struct proj63_thread_rwlock_reader *__tr = (lock); \
	rwlock_init(&__tr->backend); \
} while (0)
#endif

static inline void
proj63_thread_reader_read_lock(struct proj63_thread_rwlock_reader *lock)
{
	might_sleep();
#ifdef CONFIG_PROJ63_RWLOCK_PI
	down_read(&lock->backend);
#else
	read_lock(&lock->backend);
#endif
}

static inline void
proj63_thread_reader_read_unlock(struct proj63_thread_rwlock_reader *lock)
{
#ifdef CONFIG_PROJ63_RWLOCK_PI
	up_read(&lock->backend);
#else
	read_unlock(&lock->backend);
#endif
}

static inline void
proj63_thread_reader_write_lock(struct proj63_thread_rwlock_reader *lock)
{
	might_sleep();
#ifdef CONFIG_PROJ63_RWLOCK_PI
	down_write(&lock->backend);
#else
	write_lock(&lock->backend);
#endif
}

static inline void
proj63_thread_reader_write_unlock(struct proj63_thread_rwlock_reader *lock)
{
#ifdef CONFIG_PROJ63_RWLOCK_PI
	up_write(&lock->backend);
#else
	write_unlock(&lock->backend);
#endif
}
#endif /* !CONFIG_PREEMPT_RT */
#endif /* _LINUX_PROJ63_THREAD_RWLOCK_READER_H */
