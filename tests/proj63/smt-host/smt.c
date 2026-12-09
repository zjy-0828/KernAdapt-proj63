#define __USE_MINGW_ANSI_STDIO 1
#define _WIN32_WINNT 0x0601
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define JOBS 256
#define PAIRS 8
#define CHECK(x) do { if(!(x)){fprintf(stderr,"error line %d win32=%lu\n",__LINE__,GetLastError()); exit(2);} } while(0)
typedef struct {KAFFINITY mask; BYTE cls; WORD group;} Core;
static Core cores[256]; static int n;
static LARGE_INTEGER freq;
static HANDLE go,ready[2];
static volatile LONG done;
static int cpus[3];
static uint64_t counter(void){LARGE_INTEGER q; QueryPerformanceCounter(&q);return q.QuadPart;}
static uint64_t cpu(void){FILETIME c,e,k,u;CHECK(GetThreadTimes(GetCurrentThread(),&c,&e,&k,&u));return (((uint64_t)k.dwHighDateTime<<32)|k.dwLowDateTime)+(((uint64_t)u.dwHighDateTime<<32)|u.dwLowDateTime);}
static int first(KAFFINITY m){return __builtin_ctzll(m);}
static void pin_cpu(int id){CHECK(SetThreadAffinityMask(GetCurrentThread(),(DWORD_PTR)1<<id)!=0);}
static uint64_t compute(uint64_t x,unsigned it){for(unsigned i=0;i<it;i++){x^=x<<13;x^=x>>7;x^=x<<17;}return x;}
typedef struct {uint64_t batches,cpu,maxgap,check;} Stats;
static Stats bg[2];
static DWORD WINAPI background(LPVOID arg){int i=(int)(intptr_t)arg;pin_cpu(cpus[i+1]);SetEvent(ready[i]);WaitForSingleObject(go,INFINITE);
 uint64_t clk=cpu(),prev=counter(),x=1+i;
 while(!InterlockedCompareExchange(&done,0,0)){x=compute(x,4096);uint64_t now=counter(),gap=now-prev;if(gap>bg[i].maxgap)bg[i].maxgap=gap;prev=now;bg[i].batches++;}
 bg[i].cpu=cpu()-clk;bg[i].check=x;return 0;}
static void topology(void){DWORD size=0;GetLogicalProcessorInformationEx(RelationProcessorCore,NULL,&size);CHECK(size);
 BYTE *p=malloc(size);CHECK(p && GetLogicalProcessorInformationEx(RelationProcessorCore,(void*)p,&size));
 for(DWORD i=0;i<size;){SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX *r=(void*)(p+i);CHECK(r->Size && n<256);PROCESSOR_RELATIONSHIP *q=&r->Processor;
 if(q->GroupCount==1){cores[n]=(Core){q->GroupMask[0].Mask,((const BYTE*)q)[1],q->GroupMask[0].Group};printf("CORE,%d,%u,%u,%llx\n",n,cores[n].group,cores[n].cls,(unsigned long long)cores[n].mask);n++;}i+=r->Size;}free(p);}
int main(void){topology();CHECK(QueryPerformanceFrequency(&freq));printf("FREQ,%lld\n",freq.QuadPart);DWORD_PTR process,system;CHECK(GetProcessAffinityMask(GetCurrentProcess(),&process,&system));int targets[256],nt=0;
 for(int i=0;i<n;i++)if(!cores[i].group && (cores[i].mask&process)==cores[i].mask && __builtin_popcountll(cores[i].mask)==2)targets[nt++]=i;
 CHECK(nt>=3);uint64_t reference=0;
 for(int b=0;b<PAIRS;b++){int chosen=targets[b%nt],others[256],nr=0;for(int j=0;j<nt;j++)if(targets[j]!=chosen && cores[targets[j]].cls==cores[chosen].cls)others[nr++]=targets[j];CHECK(nr>=2);
 for(int pos=0;pos<2;pos++){int split=(b+pos)%2;
 cpus[0]=first(cores[chosen].mask);cpus[1]=split?first(cores[others[0]].mask):first(cores[chosen].mask&~((DWORD_PTR)1<<cpus[0]));cpus[2]=first(cores[others[1]].mask);
 pin_cpu(cpus[0]);go=CreateEvent(NULL,TRUE,FALSE,NULL);HANDLE ts[2];memset(bg,0,sizeof(bg));InterlockedExchange(&done,0);
 for(int j=0;j<2;j++){ready[j]=CreateEvent(NULL,TRUE,FALSE,NULL);ts[j]=CreateThread(NULL,0,background,(void*)(intptr_t)j,0,NULL);CHECK(ready[j] && ts[j]);}
 CHECK(WaitForMultipleObjects(2,ready,TRUE,10000)==WAIT_OBJECT_0);
 uint64_t lat[JOBS],x=12345,clk=cpu(),start=counter();SetEvent(go);
 for(int j=0;j<JOBS;j++){uint64_t t=counter();x=compute(x,300000);lat[j]=counter()-t;}
 uint64_t wall=counter()-start,cput=cpu()-clk;InterlockedExchange(&done,1);CHECK(WaitForMultipleObjects(2,ts,TRUE,10000)==WAIT_OBJECT_0);if(!reference)reference=x;CHECK(reference==x);
 printf("RUN,%d,%d,%d,%d,%d,%d,%llu,%llu,%llu",b,pos,split,cpus[0],cpus[1],cpus[2],wall,cput,x);
 for(int j=0;j<2;j++){printf(",%llu,%llu,%llu,%llu",bg[j].batches,bg[j].cpu,bg[j].maxgap,bg[j].check);CloseHandle(ts[j]);CloseHandle(ready[j]);}puts("");CloseHandle(go);
 for(int j=0;j<JOBS;j++)printf("JOB,%d,%d,%d,%llu\n",b,split,j,lat[j]);fflush(stdout);
 }}return 0;}

