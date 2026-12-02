// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <signal.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/random.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#define CHECK(x) do { if(!(x)){fprintf(stderr,"FAIL %d: %s errno=%d\n",__LINE__,#x,errno);exit(1);} } while(0)
struct params { uint32_t size,prot,flags,reserved[13]; };
typedef long (*rng_fn)(void*,size_t,unsigned,void*,size_t);
static rng_fn signal_rng;
static void *signal_state;
static size_t signal_size;
static volatile sig_atomic_t signal_seen,signal_errors,fork_mode,fork_role,fork_child,inside_random;
static void reenter(int signum){
 (void)signum;unsigned char bytes[16];
 if(fork_mode&&!fork_role&&inside_random){
  pid_t child=_Fork();
  if(child<0)signal_errors++;
  else if(!child)fork_role=1;
  else{fork_role=2;fork_child=child;}
 }
 if(signal_rng(bytes,sizeof(bytes),0,signal_state,signal_size)!=sizeof(bytes))signal_errors++;
 signal_seen++;
}
static void *libc_random_worker(void *unused){
 (void)unused;unsigned char bytes[16];
 for(unsigned i=0;i<63;i++)if(getrandom(bytes,sizeof(bytes),0)!=sizeof(bytes)||!memcmp(bytes,(unsigned char[16]){0},16))return (void*)1;
 return 0;
}
static void libc_random_consumer(void){
 CHECK(!libc_random_worker(0));
 pthread_t threads[4];
 for(unsigned i=0;i<4;i++)CHECK(!pthread_create(&threads[i],0,libc_random_worker,0));
 for(unsigned i=0;i<4;i++){void *result;CHECK(!pthread_join(threads[i],&result));CHECK(!result);}
 int fd[2];CHECK(!pipe(fd));pid_t child=fork();CHECK(child>=0);unsigned char a[16],b[16];
 if(!child){close(fd[0]);if(getrandom(b,sizeof(b),0)!=sizeof(b))_exit(2);if(write(fd[1],b,sizeof(b))!=sizeof(b))_exit(3);_exit(0);}
 close(fd[1]);CHECK(getrandom(a,sizeof(a),0)==sizeof(a));CHECK(read(fd[0],b,sizeof(b))==sizeof(b));CHECK(memcmp(a,b,sizeof(a)));close(fd[0]);
 int status;CHECK(waitpid(child,&status,0)==child&&WIFEXITED(status)&&!WEXITSTATUS(status));
 puts("PASS glibc getrandom public API, per-thread states and fork");
}
static int64_t ns(struct timespec t){return (int64_t)t.tv_sec*1000000000+t.tv_nsec;}
int main(int argc,char **argv){
 void *vdso=dlopen("linux-vdso.so.1",RTLD_NOW);CHECK(vdso);
 long (*clockfn)(int,struct timespec*)=dlvsym(vdso,"__kernel_clock_gettime","LINUX_2.6.39");
 long (*resfn)(int,struct timespec*)=dlvsym(vdso,"__kernel_clock_getres","LINUX_2.6.39");
 long (*tvfn)(struct timeval*,struct timezone*)=dlvsym(vdso,"__kernel_gettimeofday","LINUX_2.6.39");
 rng_fn rng=dlvsym(vdso,"__kernel_getrandom","LINUX_2.6.39");CHECK(clockfn&&resfn&&tvfn&&rng);
 if(argc>1&&!strcmp(argv[1],"--libc-random"))libc_random_consumer();
 if(argc==3&&!strcmp(argv[1],"--after-exec")){
  int64_t minimum=strtoll(argv[2],0,10);struct timespec value;
  CHECK(!clockfn(1,&value));CHECK(ns(value)>=minimum);
  CHECK(!clockfn(7,&value));CHECK(ns(value)>=minimum);
  puts("PASS vDSO exec retains monotonic and boottime epochs");return 0;
 }

 int clocks[]={0,1,4,5,6,7};
 for(int round=0;round<3;round++){
  for(unsigned i=0;i<sizeof(clocks)/sizeof(*clocks);i++){
   struct timespec a,b,c;int id=clocks[i];
   CHECK(!syscall(SYS_clock_gettime,id,&a));CHECK(!clockfn(id,&b));CHECK(!syscall(SYS_clock_gettime,id,&c));
   CHECK(ns(b)>=ns(a)-100000 && ns(b)<=ns(c)+100000);
   CHECK(!resfn(id,&b));CHECK(!syscall(SYS_clock_getres,id,&c));CHECK(ns(b)==ns(c));CHECK(!resfn(id,0));
  }
  struct timeval tv;struct timespec before,after;CHECK(!syscall(SYS_clock_gettime,0,&before));CHECK(!tvfn(&tv,0));CHECK(!syscall(SYS_clock_gettime,0,&after));
  int64_t observed=(int64_t)tv.tv_sec*1000000000+(int64_t)tv.tv_usec*1000;CHECK(observed>=ns(before)-100000&&observed<=ns(after)+100000);CHECK(!tvfn(0,0));
  // Cross the calibration expiry while the same image remains installed.
  struct timespec delay={0,300000000};CHECK(!nanosleep(&delay,0));
  struct timespec refreshed,raw;CHECK(!clockfn(0,&refreshed));CHECK(!syscall(SYS_clock_gettime,0,&raw));CHECK(ns(refreshed)>=ns(before)+299900000 && ns(refreshed)<=ns(raw)+100000);
 }
 CHECK(clockfn(-1,0)==-EINVAL);CHECK(resfn(-1,0)==-EINVAL);
 struct params p;memset(&p,0xa5,sizeof(p));CHECK(!rng(0,0,0,&p,(size_t)-1));CHECK(p.size&&p.size<=4096);CHECK(p.prot==3);for(unsigned i=0;i<13;i++)CHECK(!p.reserved[i]);
 void *state=mmap(0,4096,p.prot,p.flags,-1,0);CHECK(state!=MAP_FAILED);
 unsigned char a[1024],b[32];CHECK(rng(a,32,0,state,p.size)==32);CHECK(memcmp(a,(unsigned char[32]){0},32));
 if(argc>1&&(!strcmp(argv[1],"--signals")||!strcmp(argv[1],"--fork-signals"))){
  fork_mode=!strcmp(argv[1],"--fork-signals");
  signal_rng=rng;signal_state=state;signal_size=p.size;
  struct sigaction action={.sa_handler=reenter,.sa_flags=SA_RESTART};sigemptyset(&action.sa_mask);CHECK(!sigaction(SIGALRM,&action,0));
  struct itimerval timer={.it_interval={0,1000},.it_value={0,1000}};CHECK(!setitimer(ITIMER_REAL,&timer,0));
  struct timespec signal_now,signal_until;CHECK(!clockfn(1,&signal_now));signal_until=signal_now;
  signal_until.tv_nsec+=20000000;if(signal_until.tv_nsec>=1000000000){signal_until.tv_nsec-=1000000000;signal_until.tv_sec++;}
  unsigned iterations=0;do{inside_random=1;long count=rng(a,16,0,state,p.size);inside_random=0;CHECK(count==16);CHECK(memcmp(a,(unsigned char[16]){0},16));if(!(++iterations&127))CHECK(!clockfn(1,&signal_now));}while(iterations<20000||ns(signal_now)<ns(signal_until));
  timer=(struct itimerval){0};CHECK(!setitimer(ITIMER_REAL,&timer,0));action.sa_handler=SIG_IGN;CHECK(!sigaction(SIGALRM,&action,0));
  if(fork_role==1){static const char marker[]="PASS vDSO child resumed inside random after signal fork\n";CHECK(write(1,marker,sizeof(marker)-1)==sizeof(marker)-1);_exit(0);}
  if(fork_mode){int child_status;CHECK(fork_role==2&&fork_child>0);CHECK(waitpid(fork_child,&child_status,0)==fork_child&&WIFEXITED(child_status)&&!WEXITSTATUS(child_status));}
  CHECK(signal_seen>0&&!signal_errors);printf("PASS vDSO same-state signal reentry %d\n",(int)signal_seen);
 }
 // The partially consumed parent cache must never be duplicated in a child.
 int pipefd[2];CHECK(!pipe(pipefd));pid_t child=fork();CHECK(child>=0);
 if(!child){close(pipefd[0]);if(rng(b,32,0,state,p.size)!=32)_exit(2);if(write(pipefd[1],b,32)!=32)_exit(3);_exit(0);}
 close(pipefd[1]);CHECK(rng(a,32,0,state,p.size)==32);CHECK(read(pipefd[0],b,32)==32);CHECK(memcmp(a,b,32));close(pipefd[0]);int status;CHECK(waitpid(child,&status,0)==child&&WIFEXITED(status)&&!WEXITSTATUS(status));
 for(unsigned i=0;i<100;i++)CHECK(rng(a,16,1,state,p.size)==16);
 CHECK(rng(a,sizeof(a),0,state,p.size)==sizeof(a));CHECK(rng(a,16,8,state,p.size)==-EINVAL);
 if(argc>1&&!strcmp(argv[1],"--trames")){errno=0;long result=syscall(SYS_getrandom,a,16,6);CHECK(result==-1&&errno==EINVAL);CHECK(rng(a,16,6,state,p.size)==-EINVAL);}
 CHECK(rng(a,16,0,0,0)==16);CHECK(rng(a,16,0,(char*)state+4095,p.size)==-EFAULT);CHECK(rng(0,0,0,state,p.size)==0);
 struct timespec minimum;CHECK(!clockfn(1,&minimum));char epoch[32];snprintf(epoch,sizeof(epoch),"%lld",(long long)ns(minimum));
 child=fork();CHECK(child>=0);if(!child){execl(argv[0],argv[0],"--after-exec",epoch,(char*)0);_exit(4);}CHECK(waitpid(child,&status,0)==child&&WIFEXITED(status)&&!WEXITSTATUS(status));
 CHECK(!munmap(state,4096));puts("PASS vDSO versioned exports, realtime/monotonic/raw/coarse/boottime, expiry refresh, gettimeofday, random query/cache/fork/fallback");
 return 0;
}
