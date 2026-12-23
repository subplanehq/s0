// s0 runtime research: disk reference. clang -O2 -D_GNU_SOURCE disk_ref.c -luring -lpthread -o disk_ref
//   seq  FILE buf|direct THREADS BS_KB TOTAL_MB        sequential 1-file write, then fdatasync
//   sync FILE append|falloc|written [direct] [dsync] N  one 4 KB write + sync at a time
//   group FILE THREADS SECONDS naive|leader [direct]    4 KB durable appends from many threads
//   rand FILE thr|uring DEPTH SECONDS [direct]          4 KB random reads
#include <errno.h>
#include <fcntl.h>
#include <liburing.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#define DIE(x) do{if((x)<0){perror(#x);exit(1);}}while(0)
static uint64_t now(){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000ull+t.tv_nsec;}
static double cpu(){struct rusage r;getrusage(RUSAGE_SELF,&r);return r.ru_utime.tv_sec+r.ru_stime.tv_sec+(r.ru_utime.tv_usec+r.ru_stime.tv_usec)/1e6;}
static int cmp(const void*a,const void*b){uint64_t x=*(uint64_t*)a,y=*(uint64_t*)b;return x<y?-1:x>y;}
static int fd,T;static size_t bs,total;static _Atomic uint64_t nxt,ops;static volatile int stop;static int leader;static off_t fsz;
static void*wr(void*a){char*b=aligned_alloc(4096,bs);for(size_t i=0;i<bs;i+=8)*(uint64_t*)(b+i)=i*2654435761u;for(;;){uint64_t o=atomic_fetch_add(&nxt,bs);if(o>=total)break;*(uint64_t*)b=o;if(pwrite(fd,b,bs,o)!=(ssize_t)bs){perror("pwrite");exit(1);}}return a;}
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;static uint64_t seqq,durable;static int busy;static char*gb;static _Atomic uint64_t syncs;
static uint64_t*lat;static _Atomic uint64_t nl;
static void*gr(void*a){char*b=aligned_alloc(4096,4096);memset(b,7,4096);while(!stop){uint64_t t0=now();
  if(!leader){uint64_t o=atomic_fetch_add(&nxt,4096)%(1ull<<30);if(pwrite(fd,b,4096,o)!=4096||fdatasync(fd))exit(1);syncs++;}
  else{pthread_mutex_lock(&mu);uint64_t me=seqq++;while(durable<=me){if(!busy){busy=1;uint64_t from=durable,to=seqq;pthread_mutex_unlock(&mu);size_t n=(to-from)*4096;if(pwrite(fd,gb,n,(from*4096)%(1ull<<30))!=(ssize_t)n||fdatasync(fd))exit(1);syncs++;pthread_mutex_lock(&mu);durable=to;busy=0;pthread_cond_broadcast(&cv);}else pthread_cond_wait(&cv,&mu);}pthread_mutex_unlock(&mu);}
  uint64_t i=atomic_fetch_add(&nl,1);if(i<4000000)lat[i]=now()-t0;ops++;}return a;}
static void*rd(void*a){char*b=aligned_alloc(4096,4096);unsigned s=(uintptr_t)a*7919+1;while(!stop){off_t o=((((uint64_t)rand_r(&s))<<15^rand_r(&s))%(fsz/4096))*4096;if(pread(fd,b,4096,o)!=4096)exit(1);ops++;}return a;}
int main(int c,char**v){if(c<4)return 2;char*f=v[2];uint64_t t0;double c0;int dir=!strcmp(v[c-1],"direct");
 if(!strcmp(v[1],"seq")){int d=!strcmp(v[3],"direct");T=atoi(v[4]);bs=atoi(v[5])*1024;total=atoll(v[6])<<20;unlink(f);DIE(fd=open(f,O_RDWR|O_CREAT|(d?O_DIRECT:0),0600));DIE(fallocate(fd,0,0,total));fsync(fd);
  pthread_t p[64];t0=now();c0=cpu();for(int i=0;i<T;i++)pthread_create(p+i,0,wr,0);for(int i=0;i<T;i++)pthread_join(p[i],0);uint64_t t1=now();DIE(fdatasync(fd));uint64_t t2=now();
  printf("seq %-6s thr=%-2d bs=%zuK write %.0f MB/s, with fdatasync %.0f MB/s, cpu %.2f s/GB\n",v[3],T,bs/1024,total*1e3/(t1-t0),total*1e3/(t2-t0),(cpu()-c0)/(total/1e9));}
 else if(!strcmp(v[1],"sync")){int d=0,ds=0;for(int i=4;i<c;i++){d|=!strcmp(v[i],"direct");ds|=!strcmp(v[i],"dsync");}int N=atoi(v[c-1]);unlink(f);DIE(fd=open(f,O_RDWR|O_CREAT|(d?O_DIRECT:0)|(ds?O_DSYNC:0),0600));
  char*b=aligned_alloc(1<<20,1<<20);memset(b,1,1<<20);size_t len=((size_t)N*4096+(1<<20)-1)>>20<<20;if(!strcmp(v[3],"falloc"))DIE(fallocate(fd,0,0,len));if(!strcmp(v[3],"written"))for(size_t o=0;o<len;o+=1<<20)if(pwrite(fd,b,1<<20,o)<0)exit(1);fsync(fd);
  uint64_t*l=malloc(N*8);for(int i=0;i<N;i++){t0=now();*(int*)b=i;if(pwrite(fd,b,4096,i*4096l)!=4096)exit(1);if(!ds)DIE(fdatasync(fd));l[i]=now()-t0;}uint64_t s=0;for(int i=0;i<N;i++)s+=l[i];qsort(l,N,8,cmp);
  printf("sync %-7s %-8s %-9s mean %.0f p50 %.0f p99 %.0f max %.0f us\n",v[3],d?"direct":"buffered",ds?"O_DSYNC":"fdatasync",s/1e3/N,l[N/2]/1e3,l[N*99/100]/1e3,l[N-1]/1e3);}
 else if(!strcmp(v[1],"group")){T=atoi(v[3]);leader=!strcmp(v[5],"leader");DIE(fd=open(f,O_RDWR|O_CREAT|(dir?O_DIRECT:0),0600));struct stat st;fstat(fd,&st);if(st.st_size<(2l<<30))return puts("need a 2 GiB written file"),1;gb=aligned_alloc(4096,4<<20);memset(gb,3,4<<20);lat=malloc(4000000*8);
  pthread_t p[1024];t0=now();c0=cpu();for(long i=0;i<T;i++)pthread_create(p+i,0,gr,(void*)i);sleep(atoi(v[4]));stop=1;for(int i=0;i<T;i++)pthread_join(p[i],0);double s=(now()-t0)/1e9;uint64_t n=nl<4000000?nl:4000000;qsort(lat,n,8,cmp);
  printf("group %-6s %-8s thr=%-3d %.0f durable 4K/s, %.0f syncs/s, p50 %.0f p99 %.0f us, cpu %.1f us/op\n",v[5],dir?"direct":"buffered",T,ops/s,syncs/s,lat[n/2]/1e3,lat[n*99/100]/1e3,(cpu()-c0)*1e6/ops);}
 else{T=atoi(v[4]);DIE(fd=open(f,O_RDONLY|(dir?O_DIRECT:0)));struct stat st;fstat(fd,&st);fsz=st.st_size;posix_fadvise(fd,0,0,POSIX_FADV_DONTNEED);posix_fadvise(fd,0,0,POSIX_FADV_RANDOM);c0=cpu();t0=now();double s;
  if(!strcmp(v[3],"thr")){pthread_t p[1024];for(long i=0;i<T;i++)pthread_create(p+i,0,rd,(void*)i);sleep(atoi(v[5]));stop=1;for(int i=0;i<T;i++)pthread_join(p[i],0);}
  else{struct io_uring r;DIE(io_uring_queue_init(T,&r,IORING_SETUP_SINGLE_ISSUER|IORING_SETUP_DEFER_TASKRUN));char*b=aligned_alloc(4096,4096l*T);unsigned sd=1;uint64_t end=now()+atoi(v[5])*1000000000ull;
   for(int i=0;i<T;i++){struct io_uring_sqe*q=io_uring_get_sqe(&r);io_uring_prep_read(q,fd,b+i*4096l,4096,((((uint64_t)rand_r(&sd))<<15^rand_r(&sd))%(fsz/4096))*4096);q->user_data=i;}
   while(now()<end){io_uring_submit_and_wait(&r,1);struct io_uring_cqe*e;while(!io_uring_peek_cqe(&r,&e)){if(e->res!=4096)exit(1);int i=e->user_data;io_uring_cqe_seen(&r,e);ops++;struct io_uring_sqe*q=io_uring_get_sqe(&r);io_uring_prep_read(q,fd,b+i*4096l,4096,((((uint64_t)rand_r(&sd))<<15^rand_r(&sd))%(fsz/4096))*4096);q->user_data=i;}}}
  s=(now()-t0)/1e9;printf("rand %-5s %-8s depth=%-3d %.0f IOPS, cpu %.1f us/op\n",v[3],dir?"direct":"buffered",T,ops/s,(cpu()-c0)*1e6/ops);}
}
