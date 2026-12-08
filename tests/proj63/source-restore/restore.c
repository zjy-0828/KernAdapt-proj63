#define _GNU_SOURCE
#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static uint64_t now_ns(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &ts)) { perror("clock"); exit(1); }
    return (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

static uint64_t cpu_us(struct timeval t)
{
    return (uint64_t)t.tv_sec * 1000000 + t.tv_usec;
}

static struct rusage run(char *const argv[])
{
    struct rusage usage;
    int status;
    pid_t child = fork();
    if (child == 0) {
        execv("/bin/busybox", argv);
        _exit(127);
    }
    if (child < 0 || wait4(child, &status, 0, &usage) < 0 ||
        !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        fprintf(stderr, "job failed at %s\n", argv[1]);
        exit(1);
    }
    return usage;
}

int main(void)
{
    char *const extract[] = {"busybox", "tar", "-xf", "/source.tar", NULL};
    char *const verify[] = {"busybox", "sha256sum", "-sc", "/files.sha256", NULL};
    for (int job = 0; job <= 32; ++job) {
        char path[48];
        snprintf(path, sizeof(path), "/tmp/restore-%02d", job);
        if (mkdir(path, 0700) || chdir(path)) { perror(path); return 1; }
        uint64_t start = now_ns();
        struct rusage tar = run(extract);
        uint64_t extracted = now_ns();
        struct rusage check = run(verify);
        uint64_t end = now_ns();
        uint64_t cpu = cpu_us(tar.ru_utime) + cpu_us(tar.ru_stime) +
                       cpu_us(check.ru_utime) + cpu_us(check.ru_stime);
        printf("RESTORE job=%d tar_ns=%" PRIu64 " total_ns=%" PRIu64
               " cpu_us=%" PRIu64 " rss_kib=%ld\n", job, extracted-start, end-start,
               cpu, tar.ru_maxrss > check.ru_maxrss ? tar.ru_maxrss : check.ru_maxrss);
        fflush(stdout);
    }
    return 0;
}
