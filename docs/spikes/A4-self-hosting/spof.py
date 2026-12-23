# write 200 objects, stop one machine (argv1), read them back and try writing
import os,sys,subprocess,time;sys.argv,a=[sys.argv[0],'none'],sys.argv[1]
exec(open('s3.py').read().split("if cmd=='ping'")[0])
c=cl(list(EPS.values())[0],10)
def run(f):
    ok=0;why={}
    for i in range(200):
        try:f(i);ok+=1
        except Exception as e:k=type(e).__name__+' '+str(e)[:80];why[k]=why.get(k,0)+1
    return ok,why
P=sys.argv[-1] if 0 else 'spof'+str(int(time.time()))
put=lambda p:(lambda i:c.put_object(Bucket=B,Key=f'{p}/{i}',Body=body(i,20000)))
def get(i):assert c.get_object(Bucket=B,Key=f'{P}/{i}')['Body'].read()==body(i,20000)
print('written',run(put(P)));subprocess.run(['docker','stop','-t','3',a],stdout=-3);time.sleep(int(os.environ.get("SETTLE","8")))
print('machine',a,'stopped');print('readable',run(get));print('preloaded readable',run(lambda i:c.get_object(Bucket=B,Key='small/'+str(i))['Body'].read()));print('new writes',run(put(P+'b')))
subprocess.run(['docker','start',a],stdout=-3);time.sleep(12);print('restarted: readable',run(get))
