// Extent-region model: do directly freed extents leave usable space, and does each stay in one piece?
// Best fit, 4 KB blocks. New shard is placed before an old one is freed.  extents diskGiB fullness mix turnovers seed
//  mix: wide = shard sizes log-uniform 64 KB-1 MB | packs = half the bytes are fixed 1 MB pack shards or log chunks, half wide
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <map>
#include <set>
#include <vector>
#include <random>
using namespace std; typedef unsigned u;
map<u,u> A; set<pair<u,u>> B;
void add(u s,u l){auto n=A.lower_bound(s);if(n!=A.end()&&s+l==n->first){l+=n->second;B.erase({n->second,n->first});n=A.erase(n);}
 if(n!=A.begin()){auto p=prev(n);if(p->first+p->second==s){s=p->first;l+=p->second;B.erase({p->second,p->first});A.erase(p);}}A[s]=l;B.insert({l,s});}
void take(set<pair<u,u>>::iterator i,u l){u s=i->second,n=i->first;B.erase(i);A.erase(s);if(n>l){A[s+l]=n-l;B.insert({n-l,s+l});}}
int main(int c,char**a){ if(c<6)return 1;
 u D=atof(a[1])*262144;double F=atof(a[2]);bool packs=!strcmp(a[3],"packs");double T=atof(a[4]);mt19937_64 r(atoi(a[5]));
 uniform_real_distribution<double> U(0,1);add(0,D);vector<vector<pair<u,u>>> L;unsigned long long used=0,wr=0,n=0,split=0,pieces=0;bool m=false;
 double wideMean=(1024-64)/log(16.0)/4, pp=packs?wideMean/(wideMean+256):0; // blocks; makes byte shares equal
 auto put=[&]{u z=U(r)<pp?256:(u)ceil(64*pow(16,U(r))/4);vector<pair<u,u>> v;u need=z;
   while(need){auto i=B.lower_bound({need,0});if(i==B.end()){i=prev(B.end());u l=i->first,s=i->second;take(i,l);v.push_back({s,l});need-=l;}else{u s=i->second;take(i,need);v.push_back({s,need});need=0;}}
   if(m){n++;split+=v.size()>1;pieces+=v.size();wr+=z;}L.push_back(v);used+=z;};
 auto del=[&]{size_t i=r()%L.size();for(auto&p:L[i]){add(p.first,p.second);used-=p.second;}L[i]=L.back();L.pop_back();};
 while(used<F*D)put(); double done=0;
 while(done<T){if(done>=T-2)m=true;unsigned long long b=used;put();done+=double(used-b)/D/F;while(used>F*D)del();}
 double fr=0,r64=0,r1=0,r16=0;for(auto&x:B){fr+=x.first;if(x.first>=16)r64+=x.first;if(x.first>=256)r1+=x.first;if(x.first>=4096)r16+=x.first;}
 printf("disk=%sGiB full=%.2f mix=%s shards=%zu | in more than one piece %.4f%% | share of free space in runs >=64KB %.3f >=1MB %.3f >=16MB %.3f\n",a[1],F,a[3],L.size(),100.0*split/n,r64/fr,r1/fr,r16/fr);}
