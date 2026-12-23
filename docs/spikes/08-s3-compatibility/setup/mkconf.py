import re
K="0555b35654ad1656d804","h7GhxuBLTrlhVUyxSPUKUV8r/2EI4ngqJxD7iBdBYLhwluN30JaT3Q=="
A="NOPQRSTUVWXYZABCDEFG","nopqrstuvwxyzabcdefghijklmnabcdefghijklm"
altid="56789abcdef0123456789abcdef0123456789abcdef0123456789abcdef01234"
T="HIJKLMNOPQRSTUVWXYZA","opqrstuvwxyzabcdefghijklmnopqrstuvwxyzab"
I="ABCDEFGHIJKLMNOPQRST","abcdefghijklmnopqrstuvwxyzabcdefghijklmn"
R1="A"*18+"aa","a"*40
R2="B"*18+"bb","b"*40
M="mainaccesskey","mainsecretkey123"; MA="altaccesskey","altsecretkey1234"
g=[l.split(":",1)[1].strip() for l in open("garage-keys.txt") if re.match(r"\s*(key id|secret key):",l,re.I)]
G=(g[0],g[1]); GA=(g[2],g[3])
def w(name,port,main,alt,ten,iam,r1,r2,uid,aid,extra="",region="us-east-1",tenant=""):
    s=f"""[DEFAULT]
host = localhost
port = {port}
is_secure = False
ssl_verify = False
[fixtures]
bucket prefix = {name}-{{random}}-
iam name prefix = s3-tests-
iam path prefix = /s3-tests/
"""
    def sec(t,k,u,d,e,x=""): return f"[{t}]\ndisplay_name = {d}\nuser_id = {u}\nemail = {e}\naccess_key = {k[0]}\nsecret_key = {k[1]}\n{x}"
    s+=sec("s3 main",main,uid,"M. Tester","tester@ceph.com",f"api_name = {region}\n"+extra)
    s+=sec("s3 alt",alt,aid,"john.doe","john.doe@example.com")
    s+=sec("s3 tenant",ten,"testx$9876543210abcdef0123456789abcdef0123456789abcdef0123456789abcdef" if tenant else uid,"tenanteduser","tenanteduser@example.com",f"tenant = {tenant}\n")
    s+=sec("iam",iam,"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","youruseridhere","s3@example.com")
    s+=sec("iam root",r1,"iamroot1","Root1","account1@ceph.com","account_id = RGW11111111111111111\n")
    s+=sec("iam alt root",r2,"iamroot2","Root2","account2@ceph.com","account_id = RGW22222222222222222\n")
    open(f"{name}.conf","w").write(s)
w("minio",8001,M,MA,M,M,M,MA,"mainaccesskey","altaccesskey","kms_keyid = testkey-1\n")
w("rustfs",8002,M,MA,M,M,M,MA,"mainaccesskey","altaccesskey")
w("weed",8003,K,A,T,I,K,A,"testid","s3_tests_alt")
w("rgw",8004,K,A,T,I,R1,R2,"testid",altid,"storage_classes = LUKEWARM, FROZEN\nlc_debug_interval = 10\n",region="default",tenant="testx")
w("garage",8005,G,GA,G,G,G,GA,G[0],GA[0])
