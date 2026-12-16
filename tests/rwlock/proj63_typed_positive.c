// SPDX-License-Identifier: GPL-2.0-only
/* Two solo reader acquisitions and one solo writer, in normal task context. */
#include <linux/init.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/printk.h>
#include <linux/rtmutex.h>
#include <linux/sched.h>
#include <linux/string.h>

static struct proj63_thread_rwlock_reader target;
static unsigned int payload = 0x63160001;
static int enabled;

static int __init setup(char *v)
{
	enabled = !enabled && !strcmp(v, "1") ? 1 : -1;
	return 1;
}
__setup("proj63.typed_local=", setup);

#if !defined(CONFIG_PROJ63_RWLOCK_PI) || !defined(CONFIG_PROJ63_RWLOCK_READER_PI) || !defined(CONFIG_PROJ63_RWSEM_PI) || !defined(CONFIG_PROJ63_RWSEM_READER_PI) || defined(CONFIG_PREEMPT_RT)
#error "positive selected-reader profile only"
#endif

static bool slots_clean(void)
{
	unsigned int i;

	for (i = 0; i < ARRAY_SIZE(target.bank.slots); i++) {
		struct proj63_rwsem_reader *slot = &target.bank.slots[i];

		if (slot->task || slot->depth || rt_mutex_base_is_locked(&slot->guard))
			return false;
	}
	return list_empty(&target.bank.progress.reader_waiters) &&
		list_empty(&target.bank.progress.reader_grants);
}

static int owned_reader_slot(void)
{
	unsigned int i;
	int chosen = -1;

	for (i = 0; i < ARRAY_SIZE(target.bank.slots); i++) {
		struct proj63_rwsem_reader *slot = &target.bank.slots[i];

		if (slot->task == current && slot->depth == 1 &&
		    rt_mutex_owner(&slot->guard) == current && chosen < 0)
			chosen = i;
		else if (slot->task || slot->depth ||
			 rt_mutex_base_is_locked(&slot->guard))
			return -1;
	}
	return chosen;
}

static int __init typed_positive(void)
{
	unsigned int generation;
	int slot;

	if (!enabled)
		return 0;
	if (enabled != 1)
		goto hold;
	proj63_thread_rwlock_reader_init(&target);
	if (target.backend.reader_pi != target.bank.slots ||
	    target.backend.read_progress != &target.bank.progress ||
	    rwsem_is_locked(&target.backend) || !slots_clean())
		goto hold;

	pr_info("P63TYPED START mode=positive reader_pi=1\n");
	for (generation = 1; generation <= 2; generation++) {
		bool held;

		proj63_thread_reader_read_lock(&target);
		slot = owned_reader_slot();
		held = atomic_read(&target.backend.rwbase.readers) == READER_BIAS + 1U &&
			!rt_mutex_base_is_locked(&target.backend.rwbase.rtmutex) &&
			READ_ONCE(payload) == 0x63160001;
		proj63_thread_reader_read_unlock(&target);
		if (!held || slot != 0 || rwsem_is_locked(&target.backend) ||
		    !slots_clean())
			goto hold;
		pr_info("P63TYPED READ generation=%u slot=%d depth=1 cleared=1\n",
			generation, slot);
	}
	proj63_thread_reader_write_lock(&target);
	if (!rw_base_is_write_locked(&target.backend.rwbase) || !slots_clean() ||
	    rt_mutex_owner(&target.backend.rwbase.rtmutex) != current) {
		proj63_thread_reader_write_unlock(&target);
		goto hold;
	}
	WRITE_ONCE(payload, READ_ONCE(payload) ^ 0x137);
	proj63_thread_reader_write_unlock(&target);
	if (READ_ONCE(payload) != 0x63160136 || rwsem_is_locked(&target.backend) ||
	    rt_mutex_base_is_locked(&target.backend.rwbase.rtmutex) ||
	    !slots_clean())
		goto hold;
	pr_info("P63TYPED WRITE exclusive=1 work=%08x cleared=1\n", READ_ONCE(payload));
	pr_info("P63TYPED END violations=0\n");
	return 0;
hold:
	pr_err("P63TYPED HOLD criteria\n");
	return -EINVAL;
}
late_initcall_sync(typed_positive);
