#!/usr/bin/env python3
"""s3.py load|verify|probe|ping  -- env AK SK REGION EPS=name=url,..."""
import os,sys,time,json,hashlib,threading,boto3,signal
from botocore.config import Config
EPS=dict(x.split('=',1) for x in os.environ['EPS'].split(','))
def cl(u,to=5):return boto3.client('s3',endpoint_url=u,aws_access_key_id=os.environ['AK'],aws_secret_access_key=os.environ['SK'],region_name=os.environ.get('REGION','us-east-1'),config=Config(connect_timeout=2,read_timeout=to,retries={'total_max_attempts':1},s3={'addressing_style':'path'},request_checksum_calculation='when_required',response_checksum_validation='when_required'))
B=os.environ.get('BUCKET','bench')
def body(i,n):
    s=hashlib.sha256(str(i).encode()).digest(); return (s*(n//32+1))[:n]
OBJ=[(f'big/{i}',1<<20) for i in range(60)]+[(f'small/{i}',4096) for i in range(200)]
cmd=sys.argv[1]
sys.excepthook=lambda t,e,b:print('ERR',t.__name__,str(e)[:300],file=sys.stderr)
if cmd=='ping': # every endpoint: PUT+GET
    for n,u in EPS.items():
        c=cl(u,3)
        try:c.create_bucket(Bucket=B)
        except Exception as e:
            if 'Already' not in str(e) and 'owned' not in str(e).lower(): pass
        c.put_object(Bucket=B,Key='ping/'+n,Body=b'x'); assert c.get_object(Bucket=B,Key='ping/'+n)['Body'].read()==b'x'
elif cmd=='load':
    c=cl(list(EPS.values())[0],30)
    for i,(k,n) in enumerate(OBJ): c.put_object(Bucket=B,Key=k,Body=body(i,n))
    print('loaded',len(OBJ))
elif cmd=='verify': # preloaded + acknowledged probe writes
    for name,u in EPS.items():
        c=cl(u,10);bad=0;why={}
        for i,(k,n) in enumerate(OBJ):
            try: ok=c.get_object(Bucket=B,Key=k)['Body'].read()==body(i,n); r='wrong bytes'
            except Exception as e: ok=False;r=str(e)[:90]
            if not ok: bad+=1;why[r]=why.get(r,0)+1
        print('verify',name,len(OBJ)-bad,'ok',bad,'bad',why)
    if len(sys.argv)>2:
        c=cl(list(EPS.values())[0],10);t=b=0
        for l in open(sys.argv[2]):
            r=json.loads(l)
            if r['op']=='put' and r['ok']:
                t+=1
                try: assert c.get_object(Bucket=B,Key=r['k'])['Body'].read()==r['k'].encode().ljust(4096,b'.')
                except Exception as e: b+=1; b<4 and print('  lost',r['k'],str(e)[:90])
        print('acked probe writes',t,'unreadable',b)
elif cmd=='probe':
    f=open(sys.argv[2],'a',buffering=1);stop=threading.Event();L=threading.Lock()
    signal.signal(signal.SIGTERM,lambda*a:stop.set())
    def run(n,u):
        c=cl(u);i=0
        while not stop.is_set():
            k=f'probe/{n}/{int(time.time()*1000)}'
            for op in('put','get'):
                t=time.time();err=None
                try:
                    if op=='put': c.put_object(Bucket=B,Key=k,Body=k.encode().ljust(4096,b'.'))
                    else: assert c.get_object(Bucket=B,Key=k)['Body'].read()==k.encode().ljust(4096,b'.'),'wrong bytes'
                except Exception as e: err=type(e).__name__+': '+str(e)[:120]
                with L: f.write(json.dumps(dict(t=t,d=round(time.time()-t,3),n=n,op=op,k=k,ok=err is None,e=err))+'\n')
                if err: break
            time.sleep(0.2)
    T=[threading.Thread(target=run,args=x) for x in EPS.items()];[t.start() for t in T]
    while not stop.is_set(): time.sleep(0.2)
    [t.join() for t in T]
elif cmd=='report': # probe.jsonl start end busy(node or -)
    a,b=float(sys.argv[3]),float(sys.argv[4]);w=sys.argv[5];R={}
    for l in open(sys.argv[2]):
        r=json.loads(l)
        if a<=r['t']<=b:
            g='busy' if r['n']==w else 'other';x=R.setdefault(g,dict(n=0,err=0,max=0,span=[None,None],why={}));x['n']+=1;x['max']=max(x['max'],r['d'])
            if not r['ok']: x['err']+=1;x['why'][r['e'][:70]]=x['why'].get(r['e'][:70],0)+1;x['span'][0]=x['span'][0] or round(r['t']-a,1);x['span'][1]=round(r['t']+r['d']-a,1)
    print(json.dumps(R,indent=1))
