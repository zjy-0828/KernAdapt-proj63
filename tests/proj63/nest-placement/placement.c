// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <unistd.h>

static pthread_mutex_t locks[2] = { PTHREAD_MUTEX_INITIALIZER, PTHREAD_MUTEX_INITIALIZER };
static atomic_int gate, ready, done;
static int trace_fd;

static void mask(int a, int b)
{
	cpu_set_t cpus;
	CPU_ZERO(&cpus);
	CPU_SET(a, &cpus);
	CPU_SET(b, &cpus);
	if (sched_setaffinity(0, sizeof(cpus), &cpus))
		abort();
}

static void *worker(void *unused)
{
	if (pthread_setname_np(pthread_self(), "P63nest"))
		abort();
	for (int i = 1; i <= 8; i++) {
		pthread_mutex_t *lock = &locks[(i - 1) % 2];
		int fallback = ((i - 1) / 2) % 2;
		mask(fallback ? 3 : 1, 2);
		while (atomic_load(&gate) != i)
			sched_yield();
		printf("PLACEMENT i=%d tid=%ld pid=%d addr=%lx fallback=%d\n",
		       i, syscall(SYS_gettid), getpid(), (unsigned long)lock, fallback);
		if (dprintf(trace_fd, "NREQ i=%d tid=%ld addr=%lx", i, syscall(SYS_gettid), (unsigned long)lock) < 0)
			abort();
		atomic_store(&ready, i);
		if (pthread_mutex_lock(lock))
			abort();
		if (dprintf(trace_fd, "NACQ i=%d cpu=%d", i, sched_getcpu()) < 0)
			abort();
		printf("ACQUIRED i=%d cpu=%d\n", i, sched_getcpu());
		if (pthread_mutex_unlock(lock))
			abort();
		atomic_store(&done, i);
	}
	return NULL;
}

int main(void)
{
	pthread_t thread;
	trace_fd = open("/sys/kernel/tracing/trace_marker", O_WRONLY);
	if (trace_fd < 0)
		return 1;
	mask(1, 1);
	if (pthread_create(&thread, NULL, worker, NULL))
		return 1;
	for (int i = 1; i <= 8; i++) {
		pthread_mutex_t *lock = &locks[(i - 1) % 2];
		if (pthread_mutex_lock(lock))
			return 1;
		atomic_store(&gate, i);
		while (atomic_load(&ready) != i)
			sched_yield();
		usleep(25000);
		if (pthread_mutex_unlock(lock))
			return 1;
		while (atomic_load(&done) != i)
			sched_yield();
	}
	return pthread_join(thread,NULL) != 0;
}
