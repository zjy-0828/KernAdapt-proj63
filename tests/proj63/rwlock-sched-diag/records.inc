#include <linux/p63_sched_probe.h>
#define DIAG_CAPACITY 48
struct diag_event { u64 t; int cpu, value; char event; };
struct diag_sample {
	atomic_t n;
	struct diag_event e[DIAG_CAPACITY];
};
struct task_struct *p63diag_high;
static struct diag_sample diag_samples[HANDOFF];
static struct diag_sample *diag_active;

void p63diag_record(char code, int value)
{
	struct diag_sample *d = smp_load_acquire(&diag_active);
	struct diag_event *e;
	int i;

	if (!d)
		return;
	i = atomic_inc_return(&d->n) - 1;
	if (i >= DIAG_CAPACITY)
		return;
	e = &d->e[i];
	e->t = ktime_get_ns();
	e->cpu = raw_smp_processor_id();
	e->value = value;
	e->event = code;
}

static void dump_diag(void)
{
	int i, j;
	for (i = 0; i < HANDOFF; i++) {
		struct diag_sample *d = &diag_samples[i];
		struct sample *s = &samples[RWLOCK][INVERSION][i];
		int n = atomic_read(&d->n);
		pr_info("P63D round %d %llu %llu %d\n", i, s->start, s->wait, n);
		for (j = 0; j < n && j < DIAG_CAPACITY; j++)
			pr_info("P63D ev %d %d %llu %d %c %d\n", i, j, d->e[j].t,
				d->e[j].cpu, d->e[j].event, d->e[j].value);
	}
}
