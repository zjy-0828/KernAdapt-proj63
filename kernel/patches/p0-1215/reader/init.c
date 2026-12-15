#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <unistd.h>

/* Guest PID 1 only. Do not run on the host. Keep the original sysfs trigger. */
static int put(const char *path, const char *s)
{
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0) { perror(path); return -1; }
    ssize_t n = write(fd, s, strlen(s));
    if (n != (ssize_t)strlen(s)) { perror(path); close(fd); return -1; }
    return close(fd);
}

static bool value(const char *path, const char *expected)
{
    char line[96];
    FILE *f = fopen(path, "r");
    if (!f) { perror(path); return false; }
    bool ok = fgets(line, sizeof(line), f) && fgetc(f)==EOF && !ferror(f);
    fclose(f);
    if (!ok) return false;
    line[strcspn(line, "\r\n")] = 0;
    return !strcmp(line, expected);
}

static bool locks_ok(void)
{
    FILE *f = fopen("/proc/lockdep_stats", "r");
    char line[512], key[128], val[64], tail;
    unsigned hits = 0;
    if (!f) { perror("lockdep_stats"); return false; }
    while (fgets(line, sizeof(line), f)) {
        int n = sscanf(line,"%127s %63s %c",key,val,&tail);
        if (n >= 1 && !strcmp(key, "debug_locks:")) {
            if (n!=2 || strcmp(val,"1")) { fclose(f); return false; }
            ++hits;
        }
    }
    bool ok = !ferror(f) && hits == 1;
    fclose(f);
    return ok;
}

static int checkpoint(const char *phase)
{
    cpu_set_t mask;
    CPU_ZERO(&mask);
    if (sched_getaffinity(0, sizeof(mask), &mask) ||
        !CPU_ISSET(0,&mask) || CPU_COUNT(&mask)!=1 || sched_getcpu()!=0 ||
        !value("/sys/devices/system/cpu/online","0-5") ||
        !value("/proc/sys/kernel/panic_on_oops","1") ||
        !value("/sys/kernel/sched_ext/state","disabled") ||
        !value("/sys/kernel/sched_ext/enable_seq","0") ||
        !locks_ok()) {
        dprintf(1,"P63_CLOUD_FAIL env phase=%s\n",phase);
        return -1;
    }
    return dprintf(1,"P63_CLOUD_ENV phase=%s cpus=0-5 current=0 allowed=0 debug_locks=1 scx=disabled enable_seq=0 panic_on_oops=1\n",phase)<0 ? -1:0;
}

int main(void)
{
    cpu_set_t a;
    int rc = 1;
    if (getpid()!=1) return 2;
    CPU_ZERO(&a);
    CPU_SET(0,&a);
    if (mount("proc","/proc","proc",0,0) || mount("sysfs","/sys","sysfs",0,0) ||
        sched_setaffinity(0,sizeof(a),&a) ||
        put("/proc/sys/kernel/sched_rt_runtime_us","-1\n") ||
        checkpoint("before")) goto finish;
    dprintf(1,"P63RUN_TRIGGER_BEGIN selected_reader_C\n");
    if (put("/sys/module/proj63_typed_reader_fixture/parameters/run","1\n")) goto finish;
    dprintf(1,"P63RUN_TRIGGER_END selected_reader_C\n");
    if (checkpoint("after")) goto finish;
    rc=0;
finish:
    dprintf(1,"P63_CLOUD_C_RC=%d\n",rc);
    sync();
    reboot(RB_POWER_OFF);
    for (;;) pause();
}
