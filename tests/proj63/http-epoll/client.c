#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

enum { CLIENTS = 8, REQUESTS = 2048 };
struct worker {
    unsigned id;
    unsigned successes;
    int error;
    uint64_t elapsed[REQUESTS], done;
};
static struct worker workers[CLIENTS];
static pthread_barrier_t start_line;
static uint64_t now_ns(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC_RAW,&t)) abort();
    return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;
}

static int request(void)
{
    const char ask[]="GET /health/live HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n";
    struct sockaddr_in peer={.sin_family=AF_INET,.sin_port=htons(8080),.sin_addr.s_addr=htonl(INADDR_LOOPBACK)};
    struct timeval timeout={.tv_sec=5};
    char buf[4096];
    size_t sent=0, size=0;
    int rc=-1, fd=socket(AF_INET,SOCK_STREAM|SOCK_CLOEXEC,0);
    if (fd<0) return -1;
    if (setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof(timeout)) ||
        setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof(timeout)) ||
        connect(fd,(struct sockaddr *)&peer,sizeof(peer))) goto end;
    while (sent<sizeof(ask)-1) {
        ssize_t n=send(fd,ask+sent,sizeof(ask)-1-sent,MSG_NOSIGNAL);
        if (n<0 && errno==EINTR) continue;
        if (n<=0) goto end;
        sent+=n;
    }
    for (;;) {
        if (size==sizeof(buf)-1) goto end;
        ssize_t n=read(fd,buf+size,sizeof(buf)-1-size);
        if (n<0 && errno==EINTR) continue;
        if (n<0) goto end;
        if (!n) break;
        size+=n;
    }
    buf[size]=0;
    char *body=strstr(buf,"\r\n\r\n");
    if (!strncmp(buf,"HTTP/1.1 200 OK\r\n",17) && body &&
        strstr(buf,"\r\nContent-Length: 8\r\n") && !strcmp(body+4,"live-ok\n")) rc=0;
end:
    close(fd);
    return rc;
}

static void *client(void *arg)
{
    struct worker *w=arg;
    pthread_barrier_wait(&start_line);
    for (unsigned i=0;i<REQUESTS;i++) {
        uint64_t start=now_ns();
        if (request()!=0) { w->error=1; break; }
        w->elapsed[i]=now_ns()-start; w->successes++;
    }
    w->done=now_ns();
    return NULL;
}

int main(int argc,char **argv)
{
    if (argc==2 && !strcmp(argv[1],"--check")) return request()!=0;
    pthread_t tids[CLIENTS];
    if (pthread_barrier_init(&start_line,NULL,CLIENTS+1)) return 1;
    for (unsigned i=0;i<CLIENTS;i++) {
        workers[i].id=i;
        if (pthread_create(&tids[i],NULL,client,&workers[i])) return 1;
    }
    uint64_t begin=now_ns(),end=begin;
    pthread_barrier_wait(&start_line);
    for (unsigned i=0;i<CLIENTS;i++) {
        pthread_join(tids[i],NULL);
        if (workers[i].done>end) end=workers[i].done;
    }
    for (unsigned i=0;i<CLIENTS;i++) {
        struct worker *w=&workers[i];
        printf("HTTP_CLIENT tid=%u completed=%u err=%d wall_ns=%"PRIu64"\n",i,w->successes,w->error,w->done-begin);
        if (w->error || w->successes!=REQUESTS) return 2;
    }
    printf("HTTP_TIME ns=%"PRIu64" count=%u\n",end-begin,CLIENTS*REQUESTS);
    /* Preserve every latency outside the measurement window. */
    FILE *out=fopen("/tmp/http-latencies","w");
    if (!out) return 1;
    for (unsigned i=0;i<CLIENTS;i++)
        for (unsigned j=0;j<REQUESTS;j++)
            fprintf(out,"%u %u %"PRIu64"\n",i,j,workers[i].elapsed[j]);
    return fclose(out)!=0;
}
