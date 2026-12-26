// SPDX-License-Identifier: MIT
/* PID 1, disposable virtio guest only. Never format a host device. */
#define _GNU_SOURCE
#include <errno.h>
#include <sys/stat.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/ioctl.h>
#include <linux/fs.h>
#include <unistd.h>
#include <stdio.h>
#include <pthread.h>
#include <sched.h>
#include <stdlib.h>
#include <stdint.h>
#include <fcntl.h>
#include <string.h>
#include <stdatomic.h>
#define DEV "/dev/vda"
#define DIR "/udf"
#define REQUIRE(x) do { if (!(x)) { dprintf(2,"RW_FAIL %d errno=%d\n",__LINE__,errno); reboot(RB_AUTOBOOT); _exit(1); } } while (0)
static pthread_barrier_t begin;
static atomic_int work;
static const char *option[]={"bs=2048,uid=111,gid=222","bs=2048,uid=333,gid=444"};
static void chunk(int fd,int id,int n,int write_it)
{
	uint32_t buf[1024],check[1024];
	for (int k=0;k<1024;k++)
		buf[k]=(id<<24) + (n<<12) + k;
	if (write_it)
		REQUIRE(pwrite(fd,buf,sizeof(buf),4096LL*n)==sizeof(buf));
	REQUIRE(pread(fd,check,sizeof(check),4096LL*n)==sizeof(check));
	REQUIRE(!memcmp(buf,check,sizeof(buf)));
}
static void *actor(void *arg)
{
	long id=(long)arg;
	char path[64];
	cpu_set_t cpus;
	int fd=-1;

	CPU_ZERO(&cpus);
	CPU_SET(id+1,&cpus);
	REQUIRE(!sched_setaffinity(0,sizeof(cpus),&cpus));
	if (id<2) {
		snprintf(path,sizeof(path),DIR "/rw-%ld",id);
		fd=open(path,O_CREAT|O_EXCL|O_RDWR,0644);
		REQUIRE(fd>=0);
	}
	pthread_barrier_wait(&begin);
	if (id==2) {
		while (!atomic_load(&work))
			sched_yield();
		for (int i=0;i<16;i++)
			REQUIRE(!mount(DEV,DIR,"udf",MS_REMOUNT,option[i%2]));
	} else {
		for (int i=0;i<256;i++) {
			chunk(fd,id,i,1);
			atomic_fetch_add(&work,1);
			if (i%32==0)
				REQUIRE(!fsync(fd));
		}
		REQUIRE(!fsync(fd));
		REQUIRE(!close(fd));
	}
	return NULL;
}
int main(void)
{
	pthread_t workers[3];
	int fd=-1,ro=1;
	if (getpid()!=1)
		return 2;
	mkdir("/dev",0755);
	REQUIRE(!mount("devtmpfs","/dev","devtmpfs",0,NULL));
	REQUIRE(!mkdir(DIR,0755));
	for (int i=0;i<5000 && fd<0;i++) {
		fd=open(DEV,O_RDWR);
		if (fd<0) usleep(1000);
	}
	REQUIRE(fd>=0 && !ioctl(fd,BLKROGET,&ro) && !ro);
	REQUIRE(!close(fd));
	REQUIRE(!mount(DEV,DIR,"udf",0,option[0]));
	REQUIRE(!pthread_barrier_init(&begin,NULL,3));
	for (long i=0;i<3;i++)
		REQUIRE(!pthread_create(&workers[i],NULL,actor,(void *)i));
	for (int i=0;i<3;i++)
		REQUIRE(!pthread_join(workers[i],NULL));
	REQUIRE(atomic_load(&work)==512);
	REQUIRE(!umount(DIR));
	REQUIRE(!mount(DEV,DIR,"udf",MS_RDONLY,option[0]));
	for (int i=0;i<2;i++) {
		char path[64];

		snprintf(path,sizeof(path),DIR "/rw-%d",i);
		fd=open(path,O_RDONLY);
		REQUIRE(fd>=0);
		for (int n=0;n<256;n++)
			chunk(fd,i,n,0);
		REQUIRE(!close(fd));
	}
	REQUIRE(!umount(DIR));
	dprintf(2,"RW_PASS writers=2 chunks=512 verified=512 remount=16 unmount=2\n");
	reboot(RB_AUTOBOOT);
	return 0;
}
