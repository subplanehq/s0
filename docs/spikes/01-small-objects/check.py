# Requests a server must refuse or answer, signed by an implementation that shares no code with it.
# python3 check.py PORT. Disposable.
import hashlib,hmac,http.client,datetime,sys
def req(port,m,path,body=b'',claim=None,when=None,secret='spikesecret123'):
    t=(when or datetime.datetime.now(datetime.timezone.utc)).strftime('%Y%m%dT%H%M%SZ');d=t[:8];h=claim or hashlib.sha256(body).hexdigest();host=f'127.0.0.1:{port}'
    sh='host;x-amz-content-sha256;x-amz-date';c=f'{m}\n{path}\n\nhost:{host}\nx-amz-content-sha256:{h}\nx-amz-date:{t}\n\n{sh}\n{h}';sc=f'{d}/us-east-1/s3/aws4_request'
    k=('AWS4'+secret).encode()
    for p in (d,'us-east-1','s3','aws4_request'):k=hmac.new(k,p.encode(),'sha256').digest()
    s=hmac.new(k,f'AWS4-HMAC-SHA256\n{t}\n{sc}\n{hashlib.sha256(c.encode()).hexdigest()}'.encode(),'sha256').hexdigest()
    x=http.client.HTTPConnection('127.0.0.1',port);x.request(m,path,body,{'X-Amz-Date':t,'X-Amz-Content-Sha256':h,'Authorization':f'AWS4-HMAC-SHA256 Credential=spikeaccess/{sc}, SignedHeaders={sh}, Signature={s}'})
    r=x.getresponse();return r.status,r.read()[:90]
p=int(sys.argv[1]);old=datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(minutes=20)
print('missing key ',req(p,'GET','/bench/nope'));print('body differs',req(p,'PUT','/bench/x',b'abc',hashlib.sha256(b'abd').hexdigest()));print('20 min old  ',req(p,'GET','/bench/nope',when=old));print('wrong secret',req(p,'GET','/bench/nope',secret='x'))
print('empty body  ',req(p,'PUT','/bench/empty',b''),req(p,'GET','/bench/empty'));print('1 MiB       ',req(p,'PUT','/bench/big',b'z'*1048576),req(p,'GET','/bench/big')[0]);print('overwrite   ',req(p,'PUT','/bench/x',b'one')[0],req(p,'PUT','/bench/x',b'two')[0],req(p,'GET','/bench/x'))
