/* SPDX-License-Identifier: GPL-2.0-only */
/* Private diagnostic kernel only. A task filter precedes the expensive clock. */
#ifndef P63_SCHED_PROBE_H
#define P63_SCHED_PROBE_H
#include <linux/compiler.h>
#include <linux/types.h>
struct task_struct;
extern struct task_struct *p63diag_high;
void p63diag_record(char event, int value);
static __always_inline void p63diag(char event, struct task_struct *p, int value)
{
	if (unlikely(READ_ONCE(p63diag_high) == p))
		p63diag_record(event, value);
}
#endif
