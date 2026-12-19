// SPDX-License-Identifier: MIT
/* KernAdapt proj63, AI-assisted. Static PID 1 for the isolated UDF guest. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <linux/fs.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define KA12_CTL 0xb75a
#define DISC "/dev/vda"
#define POINT "/udf"
#define LIMIT_NS 5000000000ULL
#define A 0
#define B 1

static const char *const options[] = {
	"uid=111,gid=222,mode=438,dmode=511,umask=18",
	"uid=333,gid=444,mode=416,dmode=488,umask=7",
};
static int root;
static char boot_id[97];
static atomic_int failed;

static _Noreturn void stop(void)
{
	usleep(50000);
	dprintf(STDERR_FILENO, "KA_GUEST_DONE\n");
	sleep(15);
	for (;;)
		pause();
}

static _Noreturn void fail(int line, const char *what, int error)
{
	if (!atomic_exchange(&failed, 1)) {
		printf("KA_UDF_FAIL id=%s line=%d op=%s errno=%d tid=%ld\n",
		       boot_id, line, what, error, syscall(SYS_gettid));
		stop();
	}
	for (;;)
		pause();
}

#define REQ(c) do { if (!(c)) fail(__LINE__, #c, errno); } while (0)
#define THREAD(c) do { int e_ = (c); if (e_) fail(__LINE__, #c, e_); } while (0)

static unsigned long long now_ns(void)
{
	struct timespec t;

	REQ(clock_gettime(CLOCK_MONOTONIC, &t) == 0);
	return (unsigned long long)t.tv_sec * 1000000000ULL + t.tv_nsec;
}

static void pin(int cpu)
{
	cpu_set_t mask;

	CPU_ZERO(&mask);
	CPU_SET(cpu, &mask);
	REQ(sched_setaffinity(0, sizeof(mask), &mask) == 0);
}

static void setup(void)
{
	char line[4096], *tok;
	int fd, ro = 0;
	ssize_t n;
	unsigned long long limit;

	REQ(!mkdir("/proc", 0755) || errno == EEXIST);
	REQ(mount("proc", "/proc", "proc", 0, NULL) == 0);
	fd = open("/proc/cmdline", O_RDONLY);
	REQ(fd >= 0);
	n = read(fd, line, sizeof(line) - 1);
	REQ(n > 0 && n < (ssize_t)sizeof(line) - 1);
	line[n] = '\0';
	REQ(!close(fd));
	REQ(strstr(line, "udf.ka_diag=1") != NULL);
	for (tok = strtok(line, " \n"); tok; tok = strtok(NULL, " \n")) {
		if (!strncmp(tok, "ka_udf_id=", 10)) {
			const char *p = tok + 10;
			size_t len = strlen(p);

			REQ(len && len < sizeof(boot_id) && !boot_id[0]);
			REQ(strspn(p, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
				   "0123456789._-") == len);
			memcpy(boot_id, p, len + 1);
		}
	}
	REQ(boot_id[0]);
	REQ(!mkdir("/dev", 0755) || errno == EEXIST);
	REQ(!mount("devtmpfs", "/dev", "devtmpfs", 0, NULL));
	/* Serialize PID 1 and kernel records through printk in this guest. */
	fd = open("/dev/kmsg", O_WRONLY);
	REQ(fd >= 0 && dup2(fd, STDOUT_FILENO) == STDOUT_FILENO);
	REQ(!close(fd));
	REQ(!mkdir(POINT, 0755) || errno == EEXIST);
	pin(0);
	limit = now_ns() + LIMIT_NS;
	while ((fd = open(DISC, O_RDONLY)) < 0) {
		REQ(errno == ENOENT && now_ns() < limit);
		usleep(1000);
	}
	REQ(!ioctl(fd, BLKROGET, &ro) && ro == 1);
	REQ(!close(fd));
	printf("KA12_BOOT id=%s dev=%s ro=%d\n", boot_id, DISC, ro);
}

static int ctl(unsigned long op)
{
	int rc = ioctl(root, KA12_CTL, op);

	if (rc < 0) {
		int error = errno;

		printf("KA12_CTL_ERROR cmd=%lu errno=%d\n", op, error);
		fail(__LINE__, "ioctl", error);
	}
	return rc;
}

static void await(unsigned long op)
{
	unsigned long long limit = now_ns() + LIMIT_NS;

	while (!ctl(op))
		REQ(now_ns() < limit);
}

static void attach(int choice)
{
	char data[160];

	snprintf(data, sizeof(data), "bs=2048,%s", options[choice]);
	REQ(!mount(DISC, POINT, "udf", MS_RDONLY, data));
	root = open(POINT, O_RDONLY | O_DIRECTORY);
	REQ(root >= 0);
	REQ(ctl(80) == 0);
}

static void detach(void)
{
	REQ(!close(root));
	REQ(!umount(POINT));
}

static void remount(int choice)
{
	REQ(!mount(DISC, POINT, "udf", MS_REMOUNT | MS_RDONLY, options[choice]));
}

/* A tuple is acceptable only if every field belongs to the same revision. */
static int lookup(int i, int directory, struct stat *s)
{
	char path[24];
	int mode;

	snprintf(path, sizeof(path), "%c%04d", directory ? 'd' : 'f', i);
	REQ(!fstatat(root, path, s, AT_SYMLINK_NOFOLLOW));
	REQ(directory ? S_ISDIR(s->st_mode) : S_ISREG(s->st_mode));
	mode = s->st_mode & 07777;
	if (s->st_uid == 111 && s->st_gid == 222 && mode == (directory ? 0755 : 0644))
		return A;
	if (s->st_uid == 333 && s->st_gid == 444 && mode == (directory ? 0750 : 0640))
		return B;
	printf("KA12_BAD path=%s uid=%u gid=%u mode=%o\n", path,
	       s->st_uid, s->st_gid, mode);
	fail(__LINE__, "mixed_tuple", 0);
}

static void pair(int i, int expected)
{
	struct stat f, d;

	REQ(lookup(i, 0, &f) == expected);
	REQ(lookup(i, 1, &d) == expected);
	printf("KA12_PAIR i=%d f=%u,%u,%o d=%u,%u,%o\n", i,
	       f.st_uid, f.st_gid, f.st_mode & 07777,
	       d.st_uid, d.st_gid, d.st_mode & 07777);
}

struct actor {
	int role, mode, tid, a, b;
	struct stat observed;
};

static void *worker(void *arg)
{
	struct actor *a = arg;
	int r = a->role;
	struct sched_param p = { .sched_priority = r == 2 ? 80 : 10 + 10 * r };

	pin(r + 1);
	REQ(!sched_setscheduler(0, SCHED_FIFO, &p));
	a->tid = syscall(SYS_gettid);
	REQ(!ctl(20 + r));
	switch (a->mode) {
	case 1:
		if (!r)
			remount(A);
		else
			REQ(lookup(4, 0, &a->observed) == A);
		break;
	case 2:
		if (r == 2)
			remount(B);
		else
			REQ(lookup(5, r, &a->observed) == A);
		break;
	case 3:
		if (!r)
			remount(A);
		else
			REQ(!ctl(50));
		break;
	case 4:
		remount(!r ? B : A);
		break;
	default:
		fail(__LINE__, "mode", 0);
	}
	REQ(!ctl(60));
	return NULL;
}

static void contend(int mode)
{
	struct actor a[3] = { 0 };
	pthread_t thread[3];
	int r;

	printf("KA12_START m=%d\n", mode);
	REQ(!ctl(10 + mode));
	for (r = 0; r < 3; r++) {
		if (r == 1 && mode != 2)
			continue;
		a[r].mode = mode;
		a[r].role = r;
		THREAD(pthread_create(&thread[r], NULL, worker, &a[r]));
		if (r < 2)
			await(30 + r);
	}
	await(40);
	if (mode == 2)
		await(41);
	for (r = 0; r < 3; r++) {
		if (r == 1 && mode != 2)
			continue;
		THREAD(pthread_join(thread[r], NULL));
	}
	printf("KA12_USER m=%d tids=%d,%d,%d\n", mode, a[0].tid, a[1].tid, a[2].tid);
	for (r = 0; r < 3; r++) {
		struct stat *s = &a[r].observed;

		if (s->st_ino)
			printf("KA12_LOOK m=%d r=%d ino=%llu tuple=%u,%u,%o\n",
			       mode, r, (unsigned long long)s->st_ino, s->st_uid,
			       s->st_gid, s->st_mode & 07777);
	}
	REQ(!ctl(70));
	if (mode > 1)
		pair(mode + 4, mode == 2 ? B : A);
	REQ(!ctl(80));
}

static atomic_int ready, running;

static void *parallel(void *arg)
{
	struct actor *a = arg;
	int i;

	pin(1 + a->role);
	atomic_fetch_add(&ready, 1);
	while (!atomic_load(&running))
		sched_yield();
	if (a->role == 2) {
		for (i = 0; i < 32; i++)
			remount(i & 1 ? A : B);
	} else {
		for (i = 9; i <= 256; i++) {
			if (lookup(i, a->role, &a->observed) == A)
				a->a++;
			else
				a->b++;
		}
	}
	return NULL;
}

static void burst(void)
{
	struct actor a[3] = { 0 };
	pthread_t thread[3];
	unsigned long long limit = now_ns() + LIMIT_NS;
	int r;

	for (r = 0; r < 3; r++) {
		a[r].role = r;
		THREAD(pthread_create(&thread[r], NULL, parallel, &a[r]));
	}
	while (atomic_load(&ready) != 3)
		REQ(now_ns() < limit);
	atomic_store(&running, 1);
	for (r = 0; r < 3; r++)
		THREAD(pthread_join(thread[r], NULL));
	printf("KA12_BURST file=%d,%d dir=%d,%d mounts=32\n",
	       a[0].a, a[0].b, a[1].a, a[1].b);
	REQ(!ctl(80));
}

int main(void)
{
	int i;

	if (getpid() != 1)
		return 2;
	setvbuf(stdout, NULL, _IONBF, 0);
	setup();
	attach(A);
	pair(1, A);
	REQ(!ctl(80));
	remount(B);
	pair(2, B);
	REQ(mount(DISC, POINT, "udf", MS_RDONLY | MS_REMOUNT, "uid=invalid") == -1);
	REQ(errno == EINVAL);
	printf("KA12_REJECT errno=%d\n", errno);
	pair(3, B);
	REQ(!ctl(80));
	for (i = 1; i <= 4; i++)
		contend(i);
	burst();
	detach();
	attach(B);
	pair(1, B);
	REQ(!ctl(80));
	detach();
	printf("KA_UDF_PASS id=%s unmounts=2\n", boot_id);
	stop();
}
