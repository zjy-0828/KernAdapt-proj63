#include <bpf/bpf.h>
#include <bpf/libbpf.h>
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <unistd.h>
#include "edge.h"
static volatile sig_atomic_t done;
static void stop(int s) {done=1;}
int main(void) {
 struct bpf_object *o=bpf_object__open_file("/bin/edge.bpf.o",NULL);
 if (!o || bpf_object__load(o)) {perror("load");return 1;}
 struct bpf_link *links[7];struct bpf_program *p;int n=0;
 bpf_object__for_each_program(p,o) {
   if(n>=7 || !(links[n]=bpf_program__attach(p)) || libbpf_get_error(links[n])){perror(bpf_program__name(p));return 2;}
   n++;
 }
 signal(SIGTERM,stop);signal(SIGINT,stop);printf("EDGE_READY programs=%d\n",n);fflush(stdout);
 while(!done)usleep(10000);
 for(int j=n-1;j>=0;j--)bpf_link__destroy(links[j]);
 unsigned int zero=0,total=0;int fd=bpf_object__find_map_fd_by_name(o,"events");
 if(bpf_map_lookup_elem(bpf_object__find_map_fd_by_name(o,"count"),&zero,&total)||total>4096){printf("EDGE_OVERFLOW count=%u\n", total);return 3;}
 for(unsigned int i=0;i<total;i++){
   struct edge_event e;if(bpf_map_lookup_elem(fd,&i,&e))return 4;
   printf("EDGE i=%u ns=%llu k=%u tid=%u lock=%llx rtm=%llx target=%u donor=%u old=%d new=%d detail=%d\n",i,e.ns,e.kind,e.tid,e.lock,e.rtm,e.target,e.donor,e.oldprio,e.newprio,e.detail);
 }
 printf("EDGE_DONE count=%u\n",total);bpf_object__close(o);return 0;
}
