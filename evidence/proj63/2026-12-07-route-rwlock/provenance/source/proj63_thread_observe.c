// SPDX-License-Identifier: GPL-2.0-only
/* Optional typed call boundaries. Never used by ordinary rwlock_t callers. */
#include <linux/export.h>
#include <linux/proj63_thread_rwlock.h>

noinline void proj63_thread_read_lock(struct proj63_thread_rwlock *lock)
{
	__proj63_thread_read_lock(lock);
}
EXPORT_SYMBOL(proj63_thread_read_lock);

noinline void proj63_thread_read_unlock(struct proj63_thread_rwlock *lock)
{
	__proj63_thread_read_unlock(lock);
}
EXPORT_SYMBOL(proj63_thread_read_unlock);

noinline void proj63_thread_write_lock(struct proj63_thread_rwlock *lock)
{
	__proj63_thread_write_lock(lock);
}
EXPORT_SYMBOL(proj63_thread_write_lock);

noinline void proj63_thread_write_unlock(struct proj63_thread_rwlock *lock)
{
	__proj63_thread_write_unlock(lock);
}
EXPORT_SYMBOL(proj63_thread_write_unlock);
