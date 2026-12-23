// s0 runtime research: C reference for cpub (same data, same 1 MiB steps, one core).
// clang -O3 -march=x86-64-v3 -mpclmul cpu_ref.c -lcrypto -o cpu_ref
#include <immintrin.h>
#include <openssl/evp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define MB 1048576ull
#define TOTAL (256*MB)
typedef unsigned char u8;
static uint64_t now(){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000ull+t.tv_nsec;}
static unsigned gm(unsigned a,unsigned b){unsigned r=0;while(b){if(b&1)r^=a;a<<=1;if(a&256)a^=285;b>>=1;}return r;}
static unsigned gi(unsigned a){unsigned r=1;for(int i=0;i<254;i++)r=gm(r,a);return r;}
static u8 T[4*8*64] __attribute__((aligned(64)));
static void tabs(int k,int m){for(int p=0;p<m;p++)for(int d=0;d<k;d++){unsigned c=gi((p+k)^d);u8*t=T+(p*k+d)*64;for(int i=0;i<32;i++)t[i]=gm(c,i&15),t[32+i]=gm(c,(i&15)<<4);}}
static inline __attribute__((always_inline)) void enc(const u8*D,u8*P,int k,int m,size_t sh){__m256i mk=_mm256_set1_epi8(15);
 for(size_t b=0;b<sh;b+=4096)for(int p=0;p<m;p++)for(size_t i=b;i<b+4096;i+=64){__m256i a0=_mm256_setzero_si256(),a1=a0;
  for(int d=0;d<k;d++){const u8*t=T+(p*k+d)*64;__m256i lo=_mm256_load_si256((void*)t),hi=_mm256_load_si256((void*)(t+32));
   __m256i x=_mm256_loadu_si256((void*)(D+d*sh+i)),y=_mm256_loadu_si256((void*)(D+d*sh+i+32));
   a0^=_mm256_shuffle_epi8(lo,x&mk)^_mm256_shuffle_epi8(hi,_mm256_srli_epi16(x,4)&mk);
   a1^=_mm256_shuffle_epi8(lo,y&mk)^_mm256_shuffle_epi8(hi,_mm256_srli_epi16(y,4)&mk);}
  _mm256_storeu_si256((void*)(P+p*sh+i),a0);_mm256_storeu_si256((void*)(P+p*sh+i+32),a1);}}
static __attribute__((noinline)) void enc83(const u8*D,u8*P){enc(D,P,8,3,MB/8);}
static __attribute__((noinline)) void enc42(const u8*D,u8*P){enc(D,P,4,2,MB/4);}
static uint64_t CT[256];static void ci(){for(uint64_t n=0;n<256;n++){uint64_t c=n;for(int i=0;i<8;i++)c=c&1?(c>>1)^0x9a6c9329ac4bc9b5ull:c>>1;CT[n]=c;}}
static inline __m128i F(__m128i x,__m128i k){return _mm_clmulepi64_si128(x,k,0x00)^_mm_clmulepi64_si128(x,k,0x11);}
static uint64_t crc64(uint64_t crc,const u8*d,size_t n){uint64_t c=~crc;size_t i=0;if(n>=256){__m128i s[8];for(int j=0;j<8;j++)s[j]=_mm_loadu_si128((void*)(d+16*j));s[0]^=_mm_cvtsi64_si128(c);
  __m128i k=_mm_set_epi64x(K1024B,K1024A),k1=_mm_set_epi64x(0x21e9761e252621ac,0xeadc41fd2ba3d420);
  for(i=128;n-i>=128;i+=128)for(int j=0;j<8;j++)s[j]=F(s[j],k)^_mm_loadu_si128((void*)(d+i+16*j));
  for(int j=1;j<8;j++)s[j]^=F(s[j-1],k1);u8 b[16];_mm_storeu_si128((void*)b,s[7]);c=0;for(int j=0;j<16;j++)c=CT[(c^b[j])&255]^(c>>8);}
 for(;i<n;i++)c=CT[(c^d[i])&255]^(c>>8);return ~c;}
static uint32_t crc32c1(uint32_t c,const u8*d,size_t n){uint64_t x=~c;for(size_t i=0;i<n;i+=8)x=_mm_crc32_u64(x,*(uint64_t*)(d+i));return ~(uint32_t)x;}
static void hash(const EVP_MD*m,const u8*d,size_t n,u8*o){EVP_MD_CTX*c=EVP_MD_CTX_new();EVP_DigestInit_ex(c,m,0);for(size_t i=0;i<n;i+=MB)EVP_DigestUpdate(c,d+i,n-i<MB?n-i:MB);unsigned l;EVP_DigestFinal_ex(c,o,&l);EVP_MD_CTX_free(c);}
int main(int ac,char**a){size_t w=ac>1?MB-1:TOTAL-1;ci();u8*D=aligned_alloc(4096,TOTAL),*P=aligned_alloc(4096,4*MB),*C=aligned_alloc(4096,MB);memset(P,0,4*MB);memset(C,0,MB);uint64_t s=88172645463325252ull;
 for(size_t i=0;i<TOTAL;i++){s^=s<<13;s^=s>>7;s^=s<<17;D[i]=s;}
 if(crc64(0,(u8*)"123456789",9)!=0xae8b14860a799888ull)return puts("crc bad"),1;
 for(int r=0;r<5;r++){uint64_t t[9];int n=0;u8 h[32];uint64_t q=0;uint32_t c=0;
  tabs(8,3);t[n++]=now();for(size_t o=0;o<TOTAL;o+=MB)enc83(D+(o&w),P);
  t[n++]=now();tabs(4,2);for(size_t o=0;o<TOTAL;o+=MB)enc42(D+(o&w),P);
  t[n++]=now();for(size_t o=0;o<TOTAL;o+=MB)c=crc32c1(c,D+(o&w),MB);
  t[n++]=now();for(size_t o=0;o<TOTAL;o+=MB)q=crc64(q,D+(o&w),MB);
  t[n++]=now();hash(EVP_sha256(),D,TOTAL/4,h);
  t[n++]=now();hash(EVP_md5(),D,TOTAL/4,h);
  t[n++]=now();for(size_t o=0;o<TOTAL;o+=MB){memcpy(C,D+(o&w),MB);__asm__ volatile(""::"r"(C):"memory");} 
  t[n++]=now();
  #define R(i,b) (unsigned long long)((b)*1000/(t[i+1]-t[i]))
  printf("c     MB/s ec8+3 %llu ec4+2 %llu crc32c %llu crc64-pclmul %llu sha256 %llu md5 %llu memcpy %llu chk %u %lu\n",R(0,TOTAL),R(1,TOTAL),R(2,TOTAL),R(3,TOTAL),R(4,TOTAL/4),R(5,TOTAL/4),R(6,TOTAL),c,q);fflush(stdout);}
}
