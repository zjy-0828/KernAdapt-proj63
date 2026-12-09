#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <semaphore.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdio.h>
static void signal_sem(sem_t *s) { assert(sem_post(s)==0); }
static void wait_sem(sem_t *s)
{
    int rc;
    do { rc=sem_wait(s); } while (rc && errno==EINTR);
    assert(!rc);
}
#include "handoff.h"

/* A request may be cancelled while H is in flight. The coordinator cannot
 * reuse the slot until the real producer acknowledges its release. */
static void *cancelled_consumer(void *arg)
{
    unsigned id=*(unsigned *)arg;
    int saved;
    assert(!pthread_setcancelstate(PTHREAD_CANCEL_DISABLE,&saved));
    assert(ack_drain(id));
    assert(!pthread_setcancelstate(saved,NULL));
    pthread_testcancel();
    return NULL;
}
int main(void)
{
    assert(!sem_init(&ack.ready,0,0));
    for(unsigned id=1;id<=2000;id++) {
        assert(ack_begin(id,id-1));
        assert(!ack_finish(id-1));
        if(id % 2) {
            assert(ack_finish(id));
            assert(!ack_finish(id));
            assert(!ack_begin(id+1,id));
            assert(ack_drain(id));
        } else {
            pthread_t t;
            assert(!pthread_create(&t,NULL,cancelled_consumer,&id));
            while(atomic_load(&ack.state)!=id*4+ARMED) sched_yield();
            assert(!pthread_cancel(t));
            assert(!ack_begin(id+1,id));
            assert(ack_finish(id));
            void *result;
            assert(!pthread_join(t,&result) && result==PTHREAD_CANCELED);
        }
        assert(!ack_drain(id));
        assert(sem_trywait(&ack.ready)==-1 && errno==EAGAIN);
    }
    puts("generations=2000 producer_first=1000 cancel_registered=1000 tokens_left=0");
    return 0;
}
