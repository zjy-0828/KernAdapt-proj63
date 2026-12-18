// SPDX-License-Identifier: GPL-2.0-only
/* Codex-assisted KVM fixture. Reuse the public F interfaces and verify both macro paths. */
#include <linux/init.h>
#include <linux/mutex.h>
#include <linux/proj63_thread_rwlock.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/sysfs.h>
#include <linux/kobject.h>
#include <linux/sched.h>
#include "../sched/sched.h"

static DEFINE_MUTEX(smoke_mutex);
static DECLARE_RWSEM(smoke_sem);
static struct proj63_thread_rwlock simple;
static struct proj63_thread_rwlock_reader typed;
static DEFINE_RWLOCK(raw);
static struct kobject *directory;

static ssize_t sanity_show(struct kobject *k, struct kobj_attribute *a, char *buf)
{
	int i, pc = preempt_count(), bad = 0;
	unsigned long flags;

	for (i = 0; i < 256; i++) {
		mutex_lock(&smoke_mutex);
		bad += !mutex_is_locked(&smoke_mutex);
		mutex_unlock(&smoke_mutex);
		if (!mutex_trylock(&smoke_mutex))
			return -EBUSY;
		mutex_unlock(&smoke_mutex);
		down_write(&smoke_sem);
		downgrade_write(&smoke_sem);
		if (!down_read_trylock(&smoke_sem))
			return -EBUSY;
		up_read(&smoke_sem);
		up_read(&smoke_sem);
		proj63_thread_read_lock(&simple);
		proj63_thread_read_unlock(&simple);
		proj63_thread_write_lock(&simple);
		proj63_thread_write_unlock(&simple);
		proj63_thread_reader_read_lock(&typed);
		proj63_thread_reader_read_unlock(&typed);
		proj63_thread_reader_write_lock(&typed);
		proj63_thread_reader_write_unlock(&typed);
		read_lock_irqsave(&raw, flags);
		bad += !irqs_disabled() || preempt_count() == pc;
		read_unlock_irqrestore(&raw, flags);
		write_lock_bh(&raw);
		bad += !in_softirq();
		write_unlock_bh(&raw);
		bad += irqs_disabled() || preempt_count() != pc || current->prio != current->normal_prio;
	}
	if (bad)
		return -EINVAL;
	return sysfs_emit(buf, "KA_SANITY mutex=%u rwsem=%u sem_reader=%u typed=%u typed_reader=%u class=%s rounds=%d bad=%d\n",
		IS_ENABLED(CONFIG_PROJ63_MUTEX_PI), IS_ENABLED(CONFIG_PROJ63_RWSEM_PI),
		IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI), IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI),
		IS_ENABLED(CONFIG_PROJ63_RWLOCK_READER_PI),
		current->sched_class == &ext_sched_class ? "EXT" :
		(current->sched_class == &fair_sched_class ? "FAIR" : "OTHER"), i, bad);
}
static struct kobj_attribute smoke_attr = __ATTR_RO(sanity);

static ssize_t clock_show(struct kobject *k, struct kobj_attribute *a, char *buf)
{
	return sysfs_emit(buf, "%llu\n", ktime_get_ns());
}
static struct kobj_attribute clock_attr = __ATTR_RO(clock);

static int __init ka_smoke_init(void)
{
	proj63_thread_rwlock_init(&simple);
	proj63_thread_rwlock_reader_init(&typed);
	directory = kobject_create_and_add("ka_smoke", kernel_kobj);
	if (!directory)
		return -ENOMEM;
	return sysfs_create_file(directory, &smoke_attr.attr) ?: sysfs_create_file(directory, &clock_attr.attr);
}
late_initcall(ka_smoke_init);
