// s0 runtime research: loopback HTTP reference. clang -O3 -march=x86-64-v3 -mpclmul -D_GNU_SOURCE http_ref.c -lpthread -o http_ref
//   http_ref serve PORT null|crcec FILE       thread per connection, 1 MiB buffer, sendfile for GET
//   http_ref load PORT put|get CONNS MB_PER_REQUEST SECONDS
#include <arpa/inet.h>
#include <fcntl.h>
#include <immintrin.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/sendfile.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <signal.h>
#include <unistd.h>
#define MB 1048576l
typedef unsigned char u8;
static unsigned gm(unsigned a,unsigned b){unsigned r=0;while(b){if(b&1)r^=a;a<<=1;if(a&256)a^=285;b>>=1;}return r;}
static unsigned gi(unsigned a){unsigned r=1;for(int i=0;i<254;i++)r=gm(r,a);return r;}
static u8 T[3*8*64] __attribute__((aligned(64)));
static void enc(const u8*D,u8*P){const int k=8,m=3;const size_t sh=MB/8;__m256i mk=_mm256_set1_epi8(15);
 for(size_t b=0;b<sh;b+=4096)for(int p=0;p<m;p++)for(size_t i=b;i<b+4096;i+=64){__m256i a0=_mm256_setzero_si256(),a1=a0;
  for(int d=0;d<k;d++){const u8*t=T+(p*k+d)*64;__m256i lo=_mm256_load_si256((void*)t),hi=_mm256_load_si256((void*)(t+32)),x=_mm256_loadu_si256((void*)(D+d*sh+i)),y=_mm256_loadu_si256((void*)(D+d*sh+i+32));
   a0^=_mm256_shuffle_epi8(lo,x&mk)^_mm256_shuffle_epi8(hi,_mm256_srli_epi16(x,4)&mk);a1^=_mm256_shuffle_epi8(lo,y&mk)^_mm256_shuffle_epi8(hi,_mm256_srli_epi16(y,4)&mk);}
  _mm256_storeu_si256((void*)(P+p*sh+i),a0);_mm256_storeu_si256((void*)(P+p*sh+i+32),a1);}}
static inline __m128i F(__m128i x,__m128i k){return _mm_clmulepi64_si128(x,k,0x00)^_mm_clmulepi64_si128(x,k,0x11);}
static __m128i crc(__m128i st,const u8*d,size_t n){__m128i k=_mm_set_epi64x(0x62242240ace5045a,0x0c32cdb31e18a84a),s[4]={st};for(size_t i=0;i<n;i+=64)for(int j=0;j<4;j++)s[j]=F(s[j],k)^_mm_loadu_si128((void*)(d+i+16*j));return s[0]^s[1]^s[2]^s[3];}
static int crcec,ffd;static off_t flen;static _Atomic long moved;static volatile int stop;static int port,put;static long req;
static void*conn(void*a){int fd=(long)a;u8*b=aligned_alloc(4096,MB),*P=aligned_alloc(4096,MB);char h[8192];int n=0;for(;;){char*e;while(!(e=memmem(h,n,"\r\n\r\n",4))){ssize_t r=recv(fd,h+n,sizeof h-n,0);if(r<=0)goto out;n+=r;}e+=4;
  if(!memcmp(h,"GET",3)){char o[128];int m=sprintf(o,"HTTP/1.1 200 OK\r\nContent-Length: %ld\r\n\r\n",(long)flen);send(fd,o,m,MSG_MORE);off_t at=0;while(at<flen)if(sendfile(fd,ffd,&at,flen-at)<=0)goto out;n=0;continue;}
  *(e-1)=0;long len=atol(strcasestr(h,"content-length:")+15);size_t f=h+n-e;memcpy(b,e,f);long got=f;__m128i c=_mm_set1_epi64x(-1);while(got<len||f){if(f<MB&&got<len){ssize_t r=recv(fd,b+f,MB-f,0);if(r<=0)goto out;f+=r;got+=r;}if(f==MB||got==len){if(crcec){if(f<MB)memset(b+f,0,MB-f);c=crc(c,b,MB);enc(b,P);asm volatile(""::"r"(P):"memory");/* else clang drops enc: parity is never read */}f=0;}}
  char o[128];int m=sprintf(o,"HTTP/1.1 200 OK\r\nx-crc: %llx\r\nContent-Length: 0\r\n\r\n",_mm_cvtsi128_si64(c));send(fd,o,m,0);n=0;}
out:close(fd);free(b);free(P);return 0;}
static void*cl(void*a){int fd=socket(AF_INET,SOCK_STREAM,0),one=1;setsockopt(fd,IPPROTO_TCP,TCP_NODELAY,&one,4);struct sockaddr_in s={AF_INET,htons(port),{htonl(INADDR_LOOPBACK)}};if(connect(fd,(void*)&s,sizeof s)){perror("connect");exit(1);}u8*b=aligned_alloc(4096,MB);for(long i=0;i<MB;i++)b[i]=i*31>>3;char h[256];
 while(!stop){if(put){int m=sprintf(h,"PUT /b/k HTTP/1.1\r\nHost: x\r\nContent-Length: %ld\r\n\r\n",req);send(fd,h,m,MSG_MORE);long s=0;while(s<req){ssize_t w=send(fd,b,req-s<MB?req-s:MB,0);if(w<=0){perror("send");exit(1);}s+=w;moved+=w;}if(recv(fd,h,256,0)<=0||memcmp(h+9,"200",3)){puts("bad reply");exit(1);}}
  else{int m=sprintf(h,"GET /b/k HTTP/1.1\r\nHost: x\r\n\r\n");send(fd,h,m,0);int n=0;char*e;char r0[8192];while(!(e=memmem(r0,n,"\r\n\r\n",4))){ssize_t r=recv(fd,r0+n,sizeof r0-n,0);if(r<=0)exit(1);n+=r;}long len=atol(strcasestr(r0,"content-length:")+15),got=n-(e+4-r0);moved+=got;while(got<len){ssize_t r=recv(fd,b,len-got<MB?len-got:MB,MSG_TRUNC);if(r<=0){puts("short get");exit(1);}got+=r;moved+=r;}}}
 return a;}
int main(int c,char**v){signal(SIGPIPE,SIG_IGN);port=atoi(v[2]);if(!strcmp(v[1],"load")){put=!strcmp(v[3],"put");int n=atoi(v[4]);req=atol(v[5])*MB;pthread_t t[2048];for(long i=0;i<n;i++)pthread_create(t+i,0,cl,(void*)i);sleep(1);long m0=moved;struct timespec a,b;clock_gettime(CLOCK_MONOTONIC,&a);sleep(atoi(v[6]));long m1=moved;clock_gettime(CLOCK_MONOTONIC,&b);printf("%s conns=%-3d %.0f MB/s\n",v[3],n,(m1-m0)/1e6/((b.tv_sec-a.tv_sec)+(b.tv_nsec-a.tv_nsec)/1e9));fflush(stdout);_exit(0);}
 for(int p=0;p<3;p++)for(int d=0;d<8;d++){unsigned x=gi((p+8)^d);u8*t=T+(p*8+d)*64;for(int i=0;i<32;i++)t[i]=gm(x,i&15),t[32+i]=gm(x,(i&15)<<4);}
 crcec=!strcmp(v[3],"crcec");ffd=open(v[4],O_RDONLY);struct stat st;fstat(ffd,&st);flen=st.st_size;int ls=socket(AF_INET,SOCK_STREAM,0),one=1;setsockopt(ls,SOL_SOCKET,SO_REUSEADDR,&one,4);struct sockaddr_in s={AF_INET,htons(port),{htonl(INADDR_LOOPBACK)}};if(bind(ls,(void*)&s,sizeof s)||listen(ls,512))return perror("bind"),1;for(;;){long fd=accept(ls,0,0);setsockopt(fd,IPPROTO_TCP,TCP_NODELAY,&one,4);pthread_t t;pthread_create(&t,0,conn,(void*)fd);pthread_detach(t);}}
