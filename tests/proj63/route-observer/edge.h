#ifndef ROUTE_OBSERVER_H
#define ROUTE_OBSERVER_H
struct edge_event {
 unsigned long long ns,lock,rtm;
 unsigned int kind,tid,target,donor;
 int oldprio,newprio,detail;
};
#endif
