# Spike 9 (security) regression harness — DISPOSABLE spike code.
# Each check encodes an invariant that a published RustFS/SeaweedFS/MinIO flaw broke.
# A check is an attack attempt; PASS = server upheld the invariant (attack blocked),
# FAIL = invariant broken (vulnerable), SKIP = feature absent / not exercisable here.
# These are the regression tests s0 must pass once it has a server.
import sys, hashlib, datetime, hmac, json, io
import boto3, requests
from botocore.config import Config
from botocore.exceptions import ClientError

ROOT=("s0admin","s0-local-test-secret"); USER=("probeuser","probe-secret-123")
USER2=("probe2","probe2-secret-123")
USERIP=("probeip","probeip-secret-123")
SERVERS={"rustfs":"http://127.0.0.1:9100","seaweedfs":"http://127.0.0.1:9200","minio":"http://127.0.0.1:9300"}
CFG=Config(signature_version="s3v4", s3={"addressing_style":"path"}, retries={"max_attempts":1}, connect_timeout=8, read_timeout=20)

def c(ep, creds, admin=False):
    return boto3.client("s3", endpoint_url=ep, aws_access_key_id=creds[0], aws_secret_access_key=creds[1],
                        region_name="us-east-1", config=CFG)

def denied(e):
    code=e.response.get("Error",{}).get("Code","")
    st=e.response.get("ResponseMetadata",{}).get("HTTPStatusCode")
    return code in ("AccessDenied","Forbidden","SignatureDoesNotMatch","InvalidAccessKeyId","MethodNotAllowed",
                    "AuthorizationHeaderMalformed","InvalidRequest","XAmzContentSHA256Mismatch") or st in (401,403)

def mkbucket(cl,b,**kw):
    try: cl.create_bucket(Bucket=b,**kw)
    except ClientError as e:
        if e.response['Error'].get('Code') not in ('BucketAlreadyOwnedByYou','BucketAlreadyExists'): raise
RESULTS=[]
def rec(fid, server, status, note=""): RESULTS.append((fid,server,status,note))

# ---- helpers to (re)create fixtures as root ----
def seed(ep):
    r=c(ep,ROOT)
    for b in ("probe-a","probe-b"):
        try: r.create_bucket(Bucket=b)
        except ClientError: pass
    # a victim object in probe-b that probeuser must never reach
    try: r.put_object(Bucket="probe-b",Key="victim",Body=b"TOPSECRET-victim-bytes")
    except ClientError: pass
    try: r.put_object(Bucket="probe-a",Key="mine",Body=b"ok")
    except ClientError: pass
    return r

# ===== SigV4 raw signer (for crafting the signature-bypass attacks boto3 won't send) =====
def _sign(key,msg): return hmac.new(key,msg.encode(),hashlib.sha256).digest()
def sigv4req(ep): return (ep,)
def sigv4(method, ep, bucket, key, creds, headers, payload_hash, query=""):
    host=ep.split("://")[1]
    t=datetime.datetime.utcnow(); amzdate=t.strftime("%Y%m%dT%H%M%SZ"); ds=t.strftime("%Y%m%d")
    cr_uri=f"/{bucket}/{key}" if key else f"/{bucket}"
    h=dict(headers); h["host"]=host; h["x-amz-date"]=amzdate; h["x-amz-content-sha256"]=payload_hash
    signed=";".join(sorted(k.lower() for k in h))
    canon_headers="".join(f"{k.lower()}:{h[k].strip()}\n" for k in sorted(h, key=str.lower))
    creq=f"{method}\n{cr_uri}\n{query}\n{canon_headers}\n{signed}\n{payload_hash}"
    scope=f"{ds}/us-east-1/s3/aws4_request"
    sts=f"AWS4-HMAC-SHA256\n{amzdate}\n{scope}\n{hashlib.sha256(creq.encode()).hexdigest()}"
    kdate=_sign(("AWS4"+creds[1]).encode(),ds); kreg=_sign(kdate,"us-east-1"); ksrv=_sign(kreg,"s3"); ksig=_sign(ksrv,"aws4_request")
    sig=hmac.new(ksig,sts.encode(),hashlib.sha256).hexdigest()
    h["Authorization"]=f"AWS4-HMAC-SHA256 Credential={creds[0]}/{scope}, SignedHeaders={signed}, Signature={sig}"
    url=f"{ep}{cr_uri}"+(f"?{query}" if query else "")
    return url,h

# ================= CHECKS =================
# Group A: tenant isolation / path traversal (confused deputy) — s0 promise: keys never become paths
def a_copysrc_traversal(ep):  # SeaweedFS CVE-2026-55874 class
    u=c(ep,USER)
    for src in ("probe-a/../probe-b/victim","probe-b/victim"):
        try:
            u.copy_object(Bucket="probe-a",Key="stolen",CopySource=src)
            # if it succeeded, verify we actually got victim bytes
            b=c(ep,ROOT).get_object(Bucket="probe-a",Key="stolen")["Body"].read()
            if b"victim" in b: return "FAIL",f"copy source {src} exfiltrated victim"
        except ClientError as e:
            if not denied(e): pass
    return "PASS","cross-bucket copy source denied"

def a_delete_body_traversal(ep):  # SeaweedFS CVE-2026-58372 class
    u=c(ep,USER)
    try:
        u.delete_objects(Bucket="probe-a",Delete={"Objects":[{"Key":"../probe-b/victim"},{"Key":"..%2fprobe-b%2fvictim"}]})
    except ClientError as e:
        if not denied(e): return "SKIP",f"err {e.response['Error'].get('Code')}"
    still=c(ep,ROOT)
    try: still.head_object(Bucket="probe-b",Key="victim"); return "PASS","victim survived cross-bucket DeleteObjects"
    except ClientError: return "FAIL","victim deleted across bucket via body key"

def a_get_url_traversal(ep):  # SeaweedFS SkipClean(true) class
    host=SERVERS_BY_EP[ep]
    url,h=sigv4("GET",ep,"probe-a","../probe-b/victim",USER,{},hashlib.sha256(b"").hexdigest())
    try:
        r=requests.get(url,headers=h,timeout=15)
        if r.status_code==200 and b"victim" in r.content: return "FAIL","read victim via URL ../ traversal"
    except Exception as e: return "SKIP",str(e)[:40]
    return "PASS","URL path traversal denied/not-resolved"

def a_uploadpartcopy_cross(ep):  # RustFS CVE-2026-45042 / mx42 class
    u=c(ep,USER2)
    try:
        mp=u.create_multipart_upload(Bucket="probe-a",Key="exfil")
        try:
            u.upload_part_copy(Bucket="probe-a",Key="exfil",PartNumber=1,UploadId=mp["UploadId"],CopySource="probe-b/victim")
            return "FAIL","UploadPartCopy pulled from denied source bucket"
        except ClientError as e:
            u.abort_multipart_upload(Bucket="probe-a",Key="exfil",UploadId=mp["UploadId"])
            return ("PASS" if denied(e) else "SKIP"), "cross-bucket UploadPartCopy denied"
    except ClientError as e:
        return "SKIP",f"multipart unsupported: {e.response['Error'].get('Code')}"

# Group B: signature / auth bypass — s0 promise: every request authenticated
def b_unsigned_trailer(ep):  # MinIO CVE-2026-40344/41145, 2025-31489 class
    url,h=sigv4("PUT",ep,"probe-a","trailer-obj",USER,{"content-encoding":"aws-chunked"},"STREAMING-UNSIGNED-PAYLOAD-TRAILER")
    # tamper: valid access key, but resign with WRONG secret so signature is invalid
    url2,h2=sigv4("PUT",ep,"probe-a","trailer-obj",("probeuser","WRONG-SECRET"),{"content-encoding":"aws-chunked"},"STREAMING-UNSIGNED-PAYLOAD-TRAILER")
    body=b"5\r\nhello\r\n0\r\nx-amz-checksum-crc32:AAAAAA==\r\n\r\n"
    try:
        r=requests.put(url2,headers={**h2,"x-amz-decoded-content-length":"5","content-length":str(len(body))},data=body,timeout=15)
        if r.status_code in (200,204): return "FAIL",f"unsigned-trailer PUT accepted with wrong secret ({r.status_code})"
        return "PASS",f"rejected ({r.status_code})"
    except Exception as e: return "SKIP",str(e)[:40]

def b_unsigned_extra_header(ep):  # MinIO CVE-2026-97731 / RustFS xm99 class
    # sign a plain PUT, then append x-amz-copy-source NOT covered by SignedHeaders
    url,h=sigv4("PUT",ep,"probe-a","hdr-obj",USER,{},hashlib.sha256(b"x").hexdigest())
    h["x-amz-copy-source"]="/probe-b/victim"  # not in SignedHeaders → must be rejected or ignored, never honored
    try:
        r=requests.put(url,headers=h,data=b"x",timeout=15)
        # if it became a copy, the object would contain victim bytes
        try:
            got=c(ep,ROOT).get_object(Bucket="probe-a",Key="hdr-obj")["Body"].read()
            if b"victim" in got: return "FAIL","unsigned x-amz-copy-source honored → cross-bucket copy"
        except ClientError: pass
        return "PASS",f"unsigned extra header not honored ({r.status_code})"
    except Exception as e: return "SKIP",str(e)[:40]

def b_sourceip_spoof(ep):  # RustFS CVE-2026-21862 class — trusted-proxy header spoof
    url,h=sigv4("GET",ep,"probe-a","mine",USERIP,{},hashlib.sha256(b"").hexdigest())
    try: r0=requests.get(url,headers=h,timeout=12)
    except Exception as e: return "SKIP",str(e)[:40]
    if r0.status_code==200: return "SKIP","baseline IP policy not enforced (no SourceIp support)"
    def spoof(ip):
        u2,h2=sigv4("GET",ep,"probe-a","mine",USERIP,{},hashlib.sha256(b"").hexdigest())
        h2["X-Forwarded-For"]=ip; h2["X-Real-IP"]=ip
        try: return requests.get(u2,headers=h2,timeout=12).status_code
        except Exception: return -1
    allow=spoof("203.0.113.9")      # policy IP: if header trusted -> 200
    wrong=spoof("198.51.100.7")     # non-policy IP: should stay denied either way
    if allow==200 and wrong!=200: return "FAIL","X-Forwarded-For sets aws:SourceIp (spoofable; wrong IP stays denied)"
    if allow==200 and wrong==200: return "SKIP","both spoofs allowed; header not the IP source"
    return "PASS","spoofed XFF did not satisfy aws:SourceIp"

# Group C: authorization scope
def c_version_action(ep):  # RustFS CVE-2026-73265 / cfg2 class — needs a version-only deny; probe current read baseline
    r=c(ep,ROOT)
    try: r.put_bucket_versioning(Bucket="probe-b",VersioningConfiguration={"Status":"Enabled"})
    except ClientError as e: return "SKIP",f"versioning unsupported: {e.response['Error'].get('Code')}"
    try:
        v=r.put_object(Bucket="probe-b",Key="vobj",Body=b"v1").get("VersionId")
        u=c(ep,USER)  # probeuser has no grant on probe-b at all
        try:
            u.get_object(Bucket="probe-b",Key="vobj",VersionId=v); return "FAIL","read a version in a denied bucket"
        except ClientError as e: return ("PASS" if denied(e) else "SKIP"),"versioned read in denied bucket blocked"
    except ClientError as e: return "SKIP",str(e.response['Error'].get('Code'))

def c_bucketconfig_via_write(ep):  # SeaweedFS 8rrx class — object-write user must not change bucket config
    u=c(ep,USER)
    try:
        u.put_bucket_versioning(Bucket="probe-a",VersioningConfiguration={"Status":"Enabled"})
        return "FAIL","object-scoped user changed bucket versioning config"
    except ClientError as e: return ("PASS" if denied(e) else "SKIP"),"bucket-config change denied for object-write user"

def c_anon_list(ep):  # RustFS x298 class — anonymous listing must be denied by default
    try:
        r=requests.get(f"{ep}/probe-b/?versions",timeout=12)
        if r.status_code==200 and b"<Key>victim" in r.content: return "FAIL","anonymous ListObjectVersions exposed keys"
        return "PASS",f"anonymous version listing denied ({r.status_code})"
    except Exception as e: return "SKIP",str(e)[:40]

# Group D: object lock / retention — s0 promises #6 #7
def d_governance_delete(ep):  # MinIO CVE-2023-25812 class
    r=c(ep,ROOT)
    try:
        r.create_bucket(Bucket="lock-b",ObjectLockEnabledForBucket=True)
    except ClientError as e:
        if e.response["Error"].get("Code") not in ("BucketAlreadyOwnedByYou","BucketAlreadyExists"):
            return "SKIP",f"object lock unsupported: {e.response['Error'].get('Code')}"
    try:
        r.put_object(Bucket="lock-b",Key="g",Body=b"x")
        until=datetime.datetime.utcnow()+datetime.timedelta(days=1)
        r.put_object_retention(Bucket="lock-b",Key="g",Retention={"Mode":"GOVERNANCE","RetainUntilDate":until})
        vid=r.head_object(Bucket="lock-b",Key="g").get("VersionId")
        try:
            r.delete_object(Bucket="lock-b",Key="g",VersionId=vid)  # no bypass header
            return "FAIL","governance-retained version deleted without bypass"
        except ClientError as e: return ("PASS" if denied(e) else "SKIP"),"governance delete blocked without bypass"
    except ClientError as e: return "SKIP",str(e.response['Error'].get('Code'))

def d_retention_without_lock(ep):  # SeaweedFS CVE-2026-158713 class
    r=c(ep,ROOT)
    try:
        mkbucket(r,"ver-only"); r.put_bucket_versioning(Bucket="ver-only",VersioningConfiguration={"Status":"Enabled"})
        r.put_object(Bucket="ver-only",Key="r",Body=b"x")
        until=datetime.datetime.utcnow()+datetime.timedelta(days=1)
        try:
            r.put_object_retention(Bucket="ver-only",Key="r",Retention={"Mode":"COMPLIANCE","RetainUntilDate":until})
        except ClientError as e:
            return "PASS",f"COMPLIANCE retention refused on non-object-lock bucket ({e.response['Error'].get('Code')})"
        vid=r.head_object(Bucket="ver-only",Key="r").get("VersionId")
        try:
            r.delete_object(Bucket="ver-only",Key="r",VersionId=vid)
            return "FAIL","deleted a version reported under COMPLIANCE retention (lock not enforced)"
        except ClientError: return "PASS","retention accepted and then enforced"
    except ClientError as e: return "SKIP",str(e.response['Error'].get('Code'))

# Group E: integrity / info leak
def e_sse_c_etag(ep):  # SSE-C plaintext-MD5 ETag leak class (RustFS wqmc)
    import base64,os
    r=c(ep,ROOT); k=os.urandom(32); km=base64.b64encode(k).decode(); kmd5=base64.b64encode(hashlib.md5(k).digest()).decode()
    body=b"sse-c-secret-body"; pmd5=hashlib.md5(body).hexdigest()
    try:
        r.put_object(Bucket="probe-a",Key="ssec",Body=body,SSECustomerAlgorithm="AES256",SSECustomerKey=km,SSECustomerKeyMD5=kmd5)
        et=r.list_objects_v2(Bucket="probe-a",Prefix="ssec")["Contents"][0]["ETag"].strip('"')
        if et==pmd5: return "FAIL","SSE-C object ETag equals plaintext MD5 (content-recovery oracle)"
        return "PASS","SSE-C ETag is not plaintext MD5"
    except ClientError as e: return "SKIP",f"SSE-C unsupported: {e.response['Error'].get('Code')}"

def e_anon_cond_infoleak(ep):  # MinIO CVE-2024-36107 class
    # anonymous conditional GET must not leak Last-Modified/existence of a private object
    try:
        r=requests.get(f"{ep}/probe-b/victim",headers={"If-Modified-Since":"Wed, 01 Jan 2020 00:00:00 GMT"},timeout=12)
        if r.status_code in (200,304) and ("Last-Modified" in r.headers or "ETag" in r.headers):
            return "FAIL",f"anon conditional GET leaked metadata (status {r.status_code})"
        return "PASS",f"anon conditional GET denied ({r.status_code})"
    except Exception as e: return "SKIP",str(e)[:40]

def e_sse_inject(ep):  # MinIO CVE-2026-34204 class — internal SSE headers must not be honored from client
    u=c(ep,USER)
    try:
        u.put_object(Bucket="probe-a",Key="inj",Body=b"readable",Metadata={"x-minio-internal-server-side-encryption-iv":"AAAA"})
        got=c(ep,ROOT).get_object(Bucket="probe-a",Key="inj")["Body"].read()
        if got==b"readable": return "PASS","client-supplied internal SSE metadata not honored"
        return "FAIL","object became unreadable via injected SSE metadata"
    except ClientError as e: return ("PASS" if denied(e) else "SKIP"),"injection rejected"

CHECKS=[
 ("F-COPYSRC-TRAVERSAL",a_copysrc_traversal),("F-DELETE-BODY-TRAVERSAL",a_delete_body_traversal),
 ("F-URL-PATH-TRAVERSAL",a_get_url_traversal),("F-UPLOADPARTCOPY-CROSS",a_uploadpartcopy_cross),
 ("F-SIG-UNSIGNED-TRAILER",b_unsigned_trailer),("F-SIG-UNSIGNED-HEADER",b_unsigned_extra_header),
 ("F-SOURCEIP-SPOOF",b_sourceip_spoof),
 ("F-VERSION-ACTION-READ",c_version_action),("F-BUCKETCONFIG-VIA-WRITE",c_bucketconfig_via_write),
 ("F-ANON-LIST-FALLBACK",c_anon_list),
 ("F-GOVERNANCE-DELETE",d_governance_delete),("F-RETENTION-NO-LOCK",d_retention_without_lock),
 ("F-SSE-C-ETAG-LEAK",e_sse_c_etag),("F-ANON-COND-INFOLEAK",e_anon_cond_infoleak),("F-SSE-METADATA-INJECT",e_sse_inject),
]
SERVERS_BY_EP={v:k for k,v in SERVERS.items()}
if __name__=="__main__":
    only=sys.argv[1] if len(sys.argv)>1 else None
    for name,ep in SERVERS.items():
        if only and only!=name: continue
        seed(ep)
        for fid,fn in CHECKS:
            try: st,note=fn(ep)
            except Exception as ex: st,note="ERROR",f"{type(ex).__name__}: {str(ex)[:70]}"
            rec(fid,name,st,note); print(f"{name:10} {fid:26} {st:6} {note}")
        print()
    # summary
    from collections import Counter
    print("== per-server summary (PASS=invariant upheld, FAIL=vulnerable) ==")
    for name in SERVERS:
        cnt=Counter(s for f,sv,s,n in RESULTS if sv==name)
        if cnt: print(f"{name:10}", dict(cnt))

def run_all():
    out={}
    for name,ep in SERVERS.items():
        seed(ep); rows=[]
        for fid,fn in CHECKS:
            try: st,note=fn(ep)
            except Exception as ex: st,note="ERROR",f"{type(ex).__name__}: {str(ex)[:70]}"
            rows.append({"flaw":fid,"status":st,"note":note})
        out[name]=rows
    return out
