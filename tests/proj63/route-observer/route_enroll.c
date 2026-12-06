#define _GNU_SOURCE
#include <sched.h>
#include <stdio.h>
#include <unistd.h>
int main(void) {
    struct sched_param p = {0};
    if (sched_setscheduler(0, 7, &p)) { perror("SCHED_EXT"); return 1; }
    usleep(20000);
    printf("ROUTE_ENROLL pid=%ld policy=%d\n", (long)getpid(), sched_getscheduler(0));
    return sched_getscheduler(0) != 7;
}
