// One storage machine under a checkpoint. Reads: 505 per second of 128 KiB on a fixed schedule, timed
// from when each was due, checksum verified. Writes: 8 streams, each doing per MiB the work of an upload
// (MD5, CRC32, 8+4 code), then writing 1.5 MiB, with fdatasync every 64 MiB.
//   gcc -O3 -march=native mix.c -lisal -lcrypto -lpthread -o mix
//   ./mix DIR SECONDS MODE
//       Modes nice, disk, small and paced combine, as in nice+small.
// To find the cause of a delay, set NOCPU, NOWRITE or NOSYNC in the environment.
// MODE  alone      no writes                      free   8 streams, direct writes, no limits
//       buffered   free, through the page cache   cpucap at most 2 streams compute at once
//       nice       writer threads at nice 19      disk   at most 2 streams write at once
//       small      256 KiB writes, one at a time  paced  small, plus a write rate that falls 30% whenever a
//                                                        read took over 2 ms in the last 50 ms, else rises
#define _GNU_SOURCE
#define OPENSSL_SUPPRESS_DEPRECATED
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>
#include <fcntl.h>
#include <pthread.h>
#include <semaphore.h>
#include <time.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <openssl/md5.h>
#include <isa-l.h>
#define MB (1<<20)
#define RSZ (128<<10)
#define FSZ (4096L*MB)
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
static void until(double t){struct timespec s={(time_t)t,(long)((t-(time_t)t)*1e9)};clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&s,0);}
static const char*dir;static double t0,t1;static int buffered,nicev;static sem_t cpu,disk;static int usecpu,usedisk;
static double lat[100000];static int nlat;static long wrote;static int rfd;static double due0;static int nextr;static unsigned badsum;static int small,paced,nocpu,nowrite,nosync;static volatile double rate=400e6,worst;static double nextw;static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static void die(const char*m){perror(m);exit(1);}
static void*reader(void*a){char*b;if(posix_memalign((void**)&b,4096,RSZ))exit(1);
  for(;;){int i=__sync_fetch_and_add(&nextr,1);double due=due0+i/505.0;if(due>=t1)return 0;until(due);
    uint64_t h=(uint64_t)(i+1)*0x9E3779B97F4A7C15ull;h^=h>>29;h*=0xBF58476D1CE4E5B9ull;off_t o=(off_t)((h>>20)%(FSZ/RSZ))*RSZ;
    if(pread(rfd,b,RSZ,o)!=RSZ)die("read");
    uint32_t c=crc32_gzip_refl(0,(unsigned char*)b,RSZ-4);if(c!=*(uint32_t*)(b+RSZ-4))__sync_fetch_and_add(&badsum,1);
    double l=now()-due;if(l>worst)worst=l;lat[__sync_fetch_and_add(&nlat,1)]=l;}}
static void*control(void*a){while(now()<t1){double w=worst;worst=0;
    if(w>2e-3)rate=rate*.7>20e6?rate*.7:20e6;else rate+=10e6;usleep(50000);}return 0;}
static void put(int fd,unsigned char*b,long pos){for(long o=0;o<3*MB/2;o+=256<<10){
    if(paced){pthread_mutex_lock(&mu);double n=now();if(nextw<n)nextw=n;double at=nextw;nextw+=(256<<10)/rate;pthread_mutex_unlock(&mu);until(at);}
    sem_wait(&disk);if(pwrite(fd,b+o,256<<10,pos+o)!=256<<10)die("write");sem_post(&disk);}}
static void*writer(void*a){long id=(long)a;if(nicev)setpriority(PRIO_PROCESS,syscall(SYS_gettid),19);
  unsigned char*b,*par[4],*src[8],mat[12*8],tab[32*8*4];if(posix_memalign((void**)&b,4096,3*MB/2))exit(1);
  for(int i=0;i<MB;i++)b[i]=rand_r(&(unsigned){i*31+id});
  gf_gen_cauchy1_matrix(mat,12,8);ec_init_tables(8,4,mat+64,tab);
  for(int i=0;i<8;i++)src[i]=b+i*(MB/8);for(int i=0;i<4;i++)par[i]=b+MB+i*(MB/8);
  char p[300];snprintf(p,300,"%s/w%ld",dir,id);int fd=open(p,O_RDWR|O_CREAT|(buffered?0:O_DIRECT),0600);if(fd<0)die("open");
  long n=0,pos=0;MD5_CTX m;MD5_Init(&m);uint32_t c=0;
  while(now()<t1){
    if(usecpu)sem_wait(&cpu);
    if(!nocpu)for(int s=0;s<4;s++){MD5_Update(&m,b+s*MB/4,MB/4);c=crc32_gzip_refl(c,b+s*MB/4,MB/4);}
    if(!nocpu)ec_encode_data(MB/8,8,4,tab,src,par);b[0]=c;
    if(usecpu)sem_post(&cpu);
    if(small&&!nowrite)put(fd,b,pos);
    if(usedisk)sem_wait(&disk);
    if(!small&&!nowrite&&pwrite(fd,b,3*MB/2,pos)!=3*MB/2)die("write");
    if(++n%64==0&&!nosync&&fdatasync(fd))die("sync");
    if(usedisk)sem_post(&disk);
    pos=(pos+3*MB/2)%(768L*MB);
    if(now()>t0)__sync_fetch_and_add(&wrote,1);}
  fdatasync(fd);return 0;}
static int cmp(const void*a,const void*b){double x=*(double*)a,y=*(double*)b;return x<y?-1:x>y;}
int main(int c,char**v){dir=v[1];double sec=atof(v[2]);const char*m=v[3];char p[300];snprintf(p,300,"%s/r",dir);
  int fd=open(p,O_RDWR|O_CREAT,0600);if(lseek(fd,0,SEEK_END)<FSZ){char*b;if(posix_memalign((void**)&b,4096,RSZ))exit(1);
    for(long o=0;o<FSZ;o+=RSZ){uint64_t x=o+7;for(int i=0;i<RSZ/8;i++){x^=x<<13;x^=x>>7;x^=x<<17;((uint64_t*)b)[i]=x;}
      *(uint32_t*)(b+RSZ-4)=crc32_gzip_refl(0,(unsigned char*)b,RSZ-4);if(pwrite(fd,b,RSZ,o)!=RSZ)die("fill");}fsync(fd);}
  close(fd);rfd=open(p,O_RDONLY|O_DIRECT);
  int w=strcmp(m,"alone")?8:0;buffered=!strcmp(m,"buffered");nicev=!!strstr(m,"nice");usecpu=!strcmp(m,"cpucap");usedisk=!!strstr(m,"disk");paced=!!strstr(m,"paced");small=paced||!!strstr(m,"small");
  nocpu=!!getenv("NOCPU");nowrite=!!getenv("NOWRITE");nosync=!!getenv("NOSYNC");
  sem_init(&cpu,0,2);sem_init(&disk,0,small?1:2);t0=now()+1;t1=t0+sec;due0=t0;
  pthread_t t[40];int n=0;for(long i=0;i<w;i++)pthread_create(&t[n++],0,writer,(void*)i);for(int i=0;i<16;i++)pthread_create(&t[n++],0,reader,0);
  if(paced)pthread_create(&t[n++],0,control,0);
  while(n)pthread_join(t[--n],0);
  qsort(lat,nlat,8,cmp);printf("%-10s reads %d  p50 %.2f  p99 %.2f  p99.9 %.2f ms  bad %u  writes %.0f MB/s\n",m,nlat,lat[nlat/2]*1e3,lat[nlat*99/100]*1e3,lat[nlat*999/1000]*1e3,badsum,wrote*1.048576/sec);}
