/* Whole-guest BPF program counters for a separate, untimed diagnostic boot. */
#include <errno.h>
#include <linux/bpf.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/syscall.h>
#include <unistd.h>

static int query(enum bpf_cmd op, union bpf_attr *attr)
{
    return syscall(__NR_bpf, op, attr, sizeof(*attr));
}

int main(void)
{
    unsigned int id = 0;
    for (;;) {
        union bpf_attr next = {.start_id = id};
        if (query(BPF_PROG_GET_NEXT_ID, &next) < 0) {
            if (errno == ENOENT) return 0;
            perror("BPF_PROG_GET_NEXT_ID"); return 1;
        }
        id = next.next_id;
        union bpf_attr get = {.prog_id = id};
        int fd = query(BPF_PROG_GET_FD_BY_ID, &get);
        if (fd < 0) { perror("BPF_PROG_GET_FD_BY_ID"); return 1; }
        struct bpf_prog_info info = {0};
        union bpf_attr attr = {.info = {.bpf_fd = fd, .info_len = sizeof(info),
                                       .info = (uintptr_t)&info}};
        if (query(BPF_OBJ_GET_INFO_BY_FD, &attr) < 0) { perror("BPF_OBJ_GET_INFO_BY_FD"); return 1; }
        printf("RESTORE_BPF id=%u name=%s runs=%llu ns=%llu\n",
               id, info.name, (unsigned long long)info.run_cnt, (unsigned long long)info.run_time_ns);
        close(fd);
    }
}
