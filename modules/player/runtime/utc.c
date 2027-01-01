// Process-local CLOCK_REALTIME source. Only shifts wall time by the offset
// to the paired host's UTC. Never change intervals or touch the system clock.
#define _GNU_SOURCE
#include <sys/time.h>
#include <sys/syscall.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
static time_t offset;
__attribute__((constructor)) static void initialize(void){
 const char *n=getenv("DASH_CLOCK_OFFSET");if(n)offset=strtol(n,NULL,10);
}
int clock_gettime(clockid_t id,struct timespec *t){
 int r=syscall(SYS_clock_gettime,id,t);
 if(!r&&(id==CLOCK_REALTIME||id==CLOCK_REALTIME_COARSE))t->tv_sec+=offset;
 return r;
}
int gettimeofday(struct timeval *t,void *tz){
 int r=syscall(SYS_gettimeofday,t,tz);
 if(!r)t->tv_sec+=offset;
 return r;
}
time_t time(time_t *t){
 struct timespec tv;
 if(clock_gettime(CLOCK_REALTIME,&tv)!=0)return (time_t)-1;
 if(t)*t=tv.tv_sec;
 return tv.tv_sec;
}
