/* Minimal, private guest. No guest filesystem or network needed. */
#include <fcntl.h>
#include <stdio.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <unistd.h>

static int run(void)
{
#ifdef TEST_RWLOCK
    const char *path = "/sys/module/proj63_rwlock_fixture/parameters/run";
    int fd;
    if (mount("sysfs", "/sys", "sysfs", 0, NULL)) {
        perror("mount sysfs");
        return 1;
    }
    fd = open(path, O_WRONLY);
    if (fd < 0) {
        perror("open run");
        return 2;
    }
    if (write(fd, "1\n", 2) != 2) {
        perror("write run");
        return 3;
    }
    if (close(fd)) {
        perror("close run");
        return 4;
    }
#endif
    /* rwsem runs earlier as a late_initcall, checked by the host. */
    return 0;
}

int main(void)
{
    int rc = getpid() == 1 ? run() : 99;
    printf("P63_OPT_PID=%d RC=%d\n", getpid(), rc);
    fflush(stdout);
    sync();
    reboot(RB_POWER_OFF);
    for (;;) pause();
}
