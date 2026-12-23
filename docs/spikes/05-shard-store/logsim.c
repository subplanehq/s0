// Shard-log cleaning model. Counts bytes and moves only; does no I/O.
// logsim N segunits fullness workload policy streams sizes turnovers seed
//  workload: uniform | hot (90% of writes to 10%) | zipf (0.99) | batch (groups of 4096 shards rewritten together, 8 at once)
//  policy: greedy (least live) | cb (LFS cost-benefit) | fifo (oldest sealed)
//  streams: 1 = new and moved data share a segment, G = separate by number of moves (capped at G-1)
//  sizes: eq = 1 unit each | mix = 1,2,4,8,16 units, equally likely
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
typedef uint32_t u32; typedef uint64_t u64; typedef uint8_t u8;
#define NONE 0xffffffffu
#define BINS 64
static u64 rs; static inline u64 rnd(void){u64 z=(rs+=0x9e3779b97f4a7c15ull);z=(z^z>>30)*0xbf58476d1ce4e5b9ull;z=(z^z>>27)*0x94d049bb133111ebull;return z^z>>31;}
static inline double rf(void){return (rnd()>>11)*0x1p-53;}
static inline u32 below(u32 n){return (u32)(((__uint128_t)rnd()*n)>>64);}
static u32 N,S,NS; static u32 *owner,*loc; static u8 *mv,*stale,*sz; static u32 *born; // born = user-write clock >> bs
static int bs; static u32 *live,*fill; static double *bsum; static u32 *cnt; static u8 *st; static u64 *sealed; // st: 0 free 1 open 2 sealed
static u32 *freel,nfree; static u32 cur[16]; static int G,policy; static u64 seq,now,uw,mw,waste,cleans; static double vict;
static void append(u32 o,int k){
  u32 z=sz?sz[o]:1,s=cur[k];
  if(s==NONE||fill[s]+z>S){ if(s!=NONE){st[s]=2;sealed[s]=++seq;waste+=S-fill[s];}
    if(!nfree){puts("OUT OF SPACE");exit(2);} s=freel[--nfree];cur[k]=s;st[s]=1;live[s]=fill[s]=cnt[s]=0;bsum[s]=0;
    memset(owner+(u64)s*S,0xff,4ull*S);}
  u32 p=s*S+fill[s];owner[p]=o;loc[o]=p;fill[s]+=z;live[s]+=z;bsum[s]+=born[o];cnt[s]++;
}
static void clean(void){
  u32 v=NONE;double best=-1;double t=(double)(now>>bs);
  for(u32 s=0;s<NS;s++) if(st[s]==2){double q;
    if(policy==0) q=(double)(S-live[s])+1; else if(policy==2) q=1e18-(double)sealed[s];
    else {double u=(double)live[s]/S,a=t-bsum[s]/cnt[s];if(a<0)a=0;q=(1-u)*(a+1)/(1+u);}
    if(q>best){best=q;v=s;}}
  vict+=(double)live[v]/S;cleans++;u64 b=(u64)v*S;
  if(live[v]) for(u32 i=0;i<S;i++){ if(i+24<S){u32 q=owner[b+i+24];if(q!=NONE)__builtin_prefetch(&loc[q]);}
    u32 o=owner[b+i]; if(o==NONE||loc[o]!=b+i)continue;
    if(mv[o]<250)mv[o]++; stale[o]=1; int k=mv[o]<G?mv[o]:G-1; append(o,k); mw+=sz?sz[o]:1;}
  live[v]=0;st[v]=0;freel[nfree++]=v;
  if(nfree>1){u32 j=below(nfree),x=freel[j];freel[j]=freel[nfree-1];freel[nfree-1]=x;}
}
static double zn,za,ze,zt; static u64 zp;
static void zinit(void){double th=.99;zn=0;for(u32 i=1;i<=N;i++)zn+=pow(i,-th);za=1/(1-th);zt=1+pow(.5,th);ze=(1-pow(2.0/N,1-th))/(1-zt/zn);
  zp=2654435761u;for(;;){u64 a=zp%N,b=N;while(b){u64 c=a%b;a=b;b=c;}if(a==1)break;zp+=2;}}
static int wl; static u32 ga[8],gi[8],gc_;
static u32 pick(void){
  switch(wl){case 0:return below(N);
  case 1:return rf()<.9?below(N/10):N/10+below(N-N/10);
  case 2:{double u=rf(),z=u*zn;u32 r=z<1?0:z<zt?1:(u32)(N*pow(ze*u-ze+1,za));if(r>=N)r=N-1;return (u32)((u64)r*(zp%N)%N);}
  default:{int g=gc_++&7;if(gi[g]>=4096){ga[g]=below(N/4096);gi[g]=0;}return ga[g]*4096+gi[g]++;}}
}
int main(int c,char**a){
  if(c<10){puts("args");return 1;}
  N=strtoul(a[1],0,10);S=strtoul(a[2],0,10);double U=atof(a[3]);
  wl=!strcmp(a[4],"uniform")?0:!strcmp(a[4],"hot")?1:!strcmp(a[4],"zipf")?2:3; policy=!strcmp(a[5],"greedy")?0:!strcmp(a[5],"cb")?1:2;
  G=atoi(a[6]);int mix=!strcmp(a[7],"mix");double T=atof(a[8]);rs=strtoull(a[9],0,10)*7919+1;
  if(wl==3)N=N/4096*4096;
  u64 tot=N; if(mix){sz=malloc(N);tot=0;for(u32 i=0;i<N;i++){sz[i]=1u<<below(5);tot+=sz[i];}}
  NS=(u32)(tot/U/S+.5);u64 P=(u64)NS*S; if(P>=NONE){puts("too big");return 1;}
  owner=malloc(4*P);loc=malloc(4ull*N);mv=calloc(N,1);stale=calloc(N,1);born=calloc(N,4);
  live=calloc(NS,4);fill=calloc(NS,4);cnt=calloc(NS,4);bsum=calloc(NS,8);st=calloc(NS,1);sealed=calloc(NS,8);freel=malloc(4*NS);
  for(u32 i=0;i<NS;i++)freel[nfree++]=NS-1-i; for(int i=0;i<16;i++)cur[i]=NONE;
  u64 W=(u64)(T*N);while((W+2ull*N)>>bs>0xfffffff0ull)bs++;
  if(wl==2)zinit(); for(int g=0;g<8;g++)gi[g]=4096;
  for(u32 i=0;i<N;i++)append(i,0);
  u32 R=G+2; u32 q[16];int qi=0;for(int i=0;i<16;i++)q[i]=pick();
  double ck[]={.05,.1,.25,.5,1};int ci=0;u64 step=(u64)N;
  printf("%s %s streams=%d %s N=%u segs=%u U=%.3f reserve=%.2f%%\n  per-turnover:",a[4],a[5],G,a[7],N,NS,(double)tot/P,100.0*R/NS);
  u64 total=W+N; // last turnover: hint refresh test
  double wa=0;u64 muw=0,mmw=0,mcl=0;double mv0=0;
  for(u64 i=0;i<total;i++){
    if(i<=W&&i&&i%step==0){double x=(double)(uw+mw)/uw;if(T<=12||i/step%4==0||i+step>=W)printf(" %.3f",x);
      if(i+3*step>W){muw+=uw;mmw+=mw;mcl+=cleans;mv0+=vict;} uw=mw=waste=cleans=0;vict=0;}
    if(i==W){ wa=(double)(muw+mmw)/muw;
      // state of the hints when nobody refreshes them
      u64 sc=0,m2=0;double b0[BINS]={0},b1[BINS]={0};for(u32 o=0;o<N;o++){sc+=mv[o]>0;m2+=mv[o];double ag=(double)((now>>bs)-born[o])*(1ull<<bs)/N;int b=ag<=0?0:(int)(8*(log2(ag)+5));if(b<0)b=0;if(b>=BINS)b=BINS-1;b0[b]++;b1[b]+=mv[o]>0;}
      double e8=0,e4=0;for(int b=0;b<BINS;b++)if(b0[b]){double p=b1[b]/b0[b];e8+=b0[b]*(1-pow(1-p,8));e4+=b0[b]*(1-pow(1-p,4));}
      printf("\n  RESULT writes=%.3f victim_live=%.3f stale=%.3f stale_any4=%.3f stale_any8=%.3f moves_per_live=%.2f\n  stale after refresh:",wa,mcl?mv0/mcl:0,(double)sc/N,e4/N,e8/N,(double)m2/N);
      memset(stale,0,N);}
    if(i>=W&&ci<5&&i-W>=(u64)(ck[ci]*N)-1){u64 sc=0;for(u32 o=0;o<N;o++)sc+=stale[o];printf(" %.2f:%.3f",ck[ci],(double)sc/N);ci++;}
    u32 o=q[qi];q[qi]=pick();__builtin_prefetch(&loc[q[qi]],1);__builtin_prefetch(&born[q[qi]],1);qi=(qi+1)&15;
    live[loc[o]/S]-=sz?sz[o]:1;loc[o]=NONE;now++;born[o]=(u32)(now>>bs);mv[o]=0;stale[o]=0;append(o,0);uw+=sz?sz[o]:1;
    while(nfree<R)clean();
  }
  // self-check: every object is where loc says, and live counts add up
  u64 sum=0;for(u32 s=0;s<NS;s++)sum+=live[s];for(u32 o=0;o<N;o++)if(owner[loc[o]]!=o){puts("\nBROKEN");return 3;}
  printf("\n  check %s\n",sum==tot?"ok":"BROKEN");return sum!=tot;
}
