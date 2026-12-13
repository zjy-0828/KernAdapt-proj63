#define _POSIX_C_SOURCE 200809L
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

/* Ordinary, standalone Linux guest lifecycle. This process owns one child. */
#define LOADER "/bin/scx_lockcoop"
#define SCX "/sys/kernel/sched_ext/"
#define OUT "/run/p63lc-loader.stdout"
#define ERR "/run/p63lc-loader.stderr"
#define LOG_MAX (128 * 1024)
#define READY_MS 15000
#define SECOND_MS 200
#define STOP_MS 10000
#define KILL_MS 2000
#define POLL_MS 50

struct snapshot { char state[24], ops[64]; unsigned long long seq; int lockdep; bool ops_visible; };

static int64_t now_ms(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}
static bool within(int64_t deadline)
{
    int64_t t = now_ms();
    return t >= 0 && t < deadline;
}
static void pause_ms(long ms)
{
    const struct timespec t = {ms / 1000, (ms % 1000) * 1000000};
    (void)nanosleep(&t, NULL);
}
static bool read_one(const char *path, char *dst, size_t cap)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return false;
    ssize_t n;
    do { n = read(fd, dst, cap - 1); } while (n < 0 && errno == EINTR);
    int failure = errno;
    (void)close(fd);
    if (n <= 0 || (size_t)n >= cap - 1 || dst[n - 1] != '\n' ||
        memchr(dst, '\n', (size_t)n - 1) || memchr(dst, '\0', (size_t)n)) {
        errno = n < 0 ? failure : EINVAL;
        return false;
    }
    dst[n - 1] = '\0';
    return true;
}
static bool gate_boot(void)
{
    char line[1024], *save = NULL;
    int match = 0;
    if (getppid() != 1 || !read_one("/proc/cmdline", line, sizeof(line))) return false;
    for (char *s = strtok_r(line, " \t", &save); s; s = strtok_r(NULL, " \t", &save)) {
        if (!strcmp(s, "p63lc.id=clean-c-lockcoop-lifecycle-1212-01")) ++match;
        else if (!strncmp(s, "p63lc.", 6) || !strncmp(s, "p63run.", 7) ||
                 !strncmp(s, "pc.", 3)) return false;
    }
    return match == 1;
}
static bool number(const char *s, unsigned long long *v)
{
    char *end;
    if (!isdigit((unsigned char)s[0])) return false;
    errno = 0;
    *v = strtoull(s, &end, 10);
    return !errno && !*end;
}
static int read_lockdep(void)
{
    FILE *f = fopen("/proc/lockdep_stats", "r");
    if (!f) return -1;
    char line[512];
    int n = 0, result = -1;
    for (int i = 0; i < 4096 && fgets(line, sizeof(line), f); ++i) {
        if (!strchr(line, '\n')) { n = -1; break; }
        char *s = line;
        while (*s == ' ' || *s == '\t') ++s;
        if (strncmp(s, "debug_locks:", 12)) continue;
        ++n;
        s += 12;
        while (*s == ' ' || *s == '\t') ++s;
        if (*s != '0' && *s != '1') { n = -1; break; }
        result = *s++ - '0';
        while (*s == ' ' || *s == '\t') ++s;
        if (*s != '\n') { n = -1; break; }
    }
    bool complete = feof(f) && !ferror(f);
    (void)fclose(f);
    return complete && n == 1 ? result : -1;
}
enum sample_result { SAMPLE_INVALID, SAMPLE_TRANSIENT, SAMPLE_OK };
static bool read_state_and_seq(struct snapshot *s)
{
    char seq[32];
    return read_one(SCX "state", s->state, sizeof(s->state)) &&
           read_one(SCX "enable_seq", seq, sizeof(seq)) && number(seq, &s->seq);
}
static bool startup_tuple_known(const struct snapshot *s)
{
    return s->seq <= 1 && (!strcmp(s->state, "disabled") ||
                          !strcmp(s->state, "enabling") ||
                          !strcmp(s->state, "enabled"));
}
static enum sample_result sample(struct snapshot *s)
{
    struct snapshot again;
    if (!read_state_and_seq(s)) return SAMPLE_INVALID;
    s->lockdep = read_lockdep();
    bool ops_read = read_one(SCX "root/ops", s->ops, sizeof(s->ops));
    bool ops_absent_or_empty = ops_read ? !s->ops[0] : errno == ENOENT;
    s->ops_visible = ops_read && s->ops[0];
    for (const unsigned char *p = (const unsigned char *)s->ops; s->ops_visible && *p; ++p)
        if (!isalnum(*p) && *p != '_' && *p != '-' && *p != '.') s->ops_visible = false;
    if (!read_state_and_seq(&again) || s->lockdep != 1 ||
        !startup_tuple_known(s) || !startup_tuple_known(&again)) return SAMPLE_INVALID;
    if (s->seq != again.seq || strcmp(s->state, again.state)) return SAMPLE_TRANSIENT;
    if (!s->ops_visible) {
        if (strcmp(s->state, "disabled") &&
            (strcmp(s->state, "enabling") || !ops_absent_or_empty)) return SAMPLE_INVALID;
        memcpy(s->ops, "unavailable", sizeof("unavailable"));
    }
    return SAMPLE_OK;
}
static void mark_state(const char *phase, const struct snapshot *s)
{
    printf("P63LC_STATE phase=%s state=%s ops=%s seq=%llu debug_locks=%d\n",
           phase, s->state, s->ops, s->seq, s->lockdep);
}
static bool state_is(const struct snapshot *s, bool on, unsigned long long seq)
{
    return s->lockdep == 1 && s->seq == seq &&
           !strcmp(s->state, on ? "enabled" : "disabled") &&
           (!on || !strcmp(s->ops, "lockcoop"));
}
/* No PID is reaped before a signal. The still-owned child PID cannot be reused. */
static int child_exited(pid_t pid)
{
    siginfo_t info;
    int r;
    do {
        memset(&info, 0, sizeof(info));
        r = waitid(P_PID, (id_t)pid, &info, WEXITED | WNOHANG | WNOWAIT);
    } while (r < 0 && errno == EINTR);
    return r < 0 ? -1 : info.si_pid == pid;
}
static bool get_exit(pid_t pid, int *status, int ms)
{
    int64_t t = now_ms();
    if (t < 0) return false;
    const int64_t deadline = t + ms;
    do {
        int exited = child_exited(pid);
        if (exited < 0) return false;
        if (exited > 0) {
            pid_t r;
            do { r = waitpid(pid, status, WNOHANG); } while (r < 0 && errno == EINTR);
            return r == pid;
        }
        pause_ms(POLL_MS);
    } while (within(deadline));
    return false;
}
static bool owned_identity(pid_t pid, const struct stat *expected, unsigned long long *stamp)
{
    char path[64], link[256], rec[512], *save = NULL;
    struct stat st;
    if (child_exited(pid) != 0) return false;
    (void)snprintf(path, sizeof(path), "/proc/%ld/exe", (long)pid);
    ssize_t n = readlink(path, link, sizeof(link));
    if (n != (ssize_t)strlen(LOADER) || memcmp(link, LOADER, (size_t)n) ||
        stat(path, &st) || st.st_dev != expected->st_dev || st.st_ino != expected->st_ino)
        return false;
    (void)snprintf(path, sizeof(path), "/proc/%ld/stat", (long)pid);
    if (!read_one(path, rec, sizeof(rec))) return false;
    char *tail = strrchr(rec, ')');
    if (!tail) return false;
    char *field = strtok_r(tail + 1, " ", &save);
    for (int i = 3; field && i < 22; ++i) field = strtok_r(NULL, " ", &save);
    return field && number(field, stamp) && *stamp > 0 && child_exited(pid) == 0;
}
static bool logs_bounded(int a, int b)
{
    struct stat x, y;
    return !fstat(a, &x) && !fstat(b, &y) && S_ISREG(x.st_mode) && S_ISREG(y.st_mode) &&
           x.st_size <= LOG_MAX && y.st_size <= LOG_MAX;
}
static void loader_child(int a, int b)
{
    struct sigaction sa = {0};
    sigset_t mask;
    sa.sa_handler = SIG_DFL;
    if (sigemptyset(&sa.sa_mask) || sigemptyset(&mask) ||
        sigaction(SIGINT, &sa, NULL) || sigaction(SIGQUIT, &sa, NULL) ||
        sigprocmask(SIG_SETMASK, &mask, NULL) ||
        dup2(a, STDOUT_FILENO) < 0 || dup2(b, STDERR_FILENO) < 0) _exit(125);
    (void)close(a);
    (void)close(b);
    char *const args[] = {LOADER, NULL};
    char *const env[] = {"PATH=/bin", "LANG=C", "LC_ALL=C", NULL};
    execve(LOADER, args, env);
    perror("P63LC_EXEC");
    _exit(127);
}
static int cleanup_fail(pid_t pid, const char *stage, bool already_interrupt)
{
    printf("P63LC_SUPERVISOR_FAIL stage=%s\n", stage);
    if (pid <= 0) return 1; /* No child or already reaped. */
    int status;
    int seen = child_exited(pid);
    if (seen == 0 && !already_interrupt) (void)kill(pid, SIGINT);
    if (!get_exit(pid, &status, already_interrupt ? 0 : STOP_MS)) {
        if (child_exited(pid) == 0) (void)kill(pid, SIGKILL);
        if (!get_exit(pid, &status, KILL_MS)) {
            puts("P63LC_CLEANUP reaped=0");
            return 1;
        }
    }
    puts("P63LC_CLEANUP reaped=1");
    return 1;
}
int main(int argc, char **argv)
{
    (void)argv;
    (void)setvbuf(stdout, NULL, _IOLBF, 0);
    struct stat expected;
    struct snapshot initial, a, b, final;
    struct sigaction child_wait = {0};
    child_wait.sa_handler = SIG_DFL;
    if (argc != 1 || getuid() != 0 || geteuid() != 0 || getpid() == 1 || !gate_boot() ||
        sigemptyset(&child_wait.sa_mask) || sigaction(SIGCHLD, &child_wait, NULL) ||
        fcntl(STDIN_FILENO, F_GETFD) < 0 || fcntl(STDOUT_FILENO, F_GETFD) < 0 ||
        fcntl(STDERR_FILENO, F_GETFD) < 0 ||
        lstat(LOADER, &expected) || !S_ISREG(expected.st_mode) ||
        sample(&initial) != SAMPLE_OK || !state_is(&initial, false, 0)) return cleanup_fail(0, "pre_start", false);
    mark_state("before", &initial);
    int fd1 = open(OUT, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd1 < 0) return cleanup_fail(0, "stdout_create", false);
    int fd2 = open(ERR, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    int64_t t = now_ms();
    if (fd2 < 0 || t < 0) return cleanup_fail(0, "stderr_or_deadline", false);
    pid_t pid = fork();
    if (!pid) loader_child(fd1, fd2);
    if (pid < 0) return cleanup_fail(0, "fork", false);
    printf("P63LC_START_CHILD pid=%ld count=1\n", (long)pid);
    const int64_t attach_deadline = t + READY_MS;
    unsigned long long start_a = 0, start_b = 0;
    bool attached = false;
    while (within(attach_deadline)) {
        if (child_exited(pid) != 0 || !logs_bounded(fd1, fd2))
            return cleanup_fail(pid, "pre_attach_child_or_log", false);
        enum sample_result result = sample(&a);
        if (result == SAMPLE_INVALID)
            return cleanup_fail(pid, "pre_attach_observation_invalid", false);
        if (result == SAMPLE_OK) {
            if (state_is(&a, true, 1)) {
                if (!owned_identity(pid, &expected, &start_a))
                    return cleanup_fail(pid, "first_owned_identity", false);
                attached = true; break;
            }
            bool enabling = !strcmp(a.state, "enabling") && a.seq <= 1 && a.lockdep == 1 &&
                            (!a.ops_visible || !strcmp(a.ops, "lockcoop"));
            if (!state_is(&a, false, 0) && !enabling)
                return cleanup_fail(pid, "unexpected_coherent_pre_attach_transition", false);
        }
        pause_ms(POLL_MS);
    }
    if (!attached) return cleanup_fail(pid, "readiness_deadline", false);
    mark_state("attached1", &a);
    printf("P63LC_OWNED phase=attached1 pid=%ld start_ticks=%llu exe=%s\n",
           (long)pid, start_a, LOADER);
    t = now_ms();
    if (t < 0) return cleanup_fail(pid, "second_snapshot_wait", false);
    const int64_t second_deadline = t + SECOND_MS;
    for (;;) {
        t = now_ms();
        if (t < 0) return cleanup_fail(pid, "second_snapshot_clock_read", false);
        if (t >= second_deadline) break;
        if (child_exited(pid) != 0 || !logs_bounded(fd1, fd2))
            return cleanup_fail(pid, "not_live_between_samples", false);
        pause_ms(POLL_MS);
    }
    if (sample(&b) != SAMPLE_OK || !state_is(&b, true, 1) ||
        !owned_identity(pid, &expected, &start_b) || start_b != start_a || !logs_bounded(fd1, fd2))
        return cleanup_fail(pid, "second_health_or_identity", false);
    mark_state("attached2", &b);
    printf("P63LC_OWNED phase=attached2 pid=%ld start_ticks=%llu exe=%s\n",
           (long)pid, start_b, LOADER);
    if (child_exited(pid) != 0 || kill(pid, SIGINT))
        return cleanup_fail(pid, "owned_sigint", false);
    printf("P63LC_SIGNAL pid=%ld signal=SIGINT delivered=1\n", (long)pid);
    int code;
    if (!get_exit(pid, &code, STOP_MS)) return cleanup_fail(pid, "graceful_exit_deadline", true);
    printf("P63LC_CHILD_EXIT pid=%ld kind=%s code=%d\n", (long)pid,
           WIFEXITED(code) ? "exit" : "signal", WIFEXITED(code) ? WEXITSTATUS(code) : WTERMSIG(code));
    if (!WIFEXITED(code) || WEXITSTATUS(code) || !logs_bounded(fd1, fd2))
        return cleanup_fail(0, "loader_exit_or_log", false);
    if (sample(&final) != SAMPLE_OK || !state_is(&final, false, 1))
        return cleanup_fail(0, "detached_health", false);
    mark_state("after", &final);
    (void)close(fd1);
    (void)close(fd2);
    puts("P63LC_CLEANUP reaped=1");
    return 0;
}
