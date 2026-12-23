"""Ask one S3 server how it answers the cases s0's design depends on.
usage: probe.py NAME ENDPOINT CONF   (reads [s3 main] keys from an s3-tests config; prints JSON)
SDK retries are off, so every answer is the server's first answer."""
import base64, configparser, json, sys, threading, uuid, zlib
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

name, endpoint, conf = sys.argv[1:4]
cp = configparser.RawConfigParser(); cp.read(conf)
def client():
    return boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1",
        aws_access_key_id=cp["s3 main"]["access_key"], aws_secret_access_key=cp["s3 main"]["secret_key"],
        config=Config(retries={"total_max_attempts": 1}, s3={"addressing_style": "path"}, max_pool_connections=4, read_timeout=30))
c = client()
out = {}
def ans(fn, **kw):
    try:
        r = fn(**kw)
        return str(r["ResponseMetadata"]["HTTPStatusCode"])
    except ClientError as e:
        return f'{e.response["ResponseMetadata"].get("HTTPStatusCode")} {e.response["Error"].get("Code")}'
    except Exception as e:
        return f"client error: {type(e).__name__}: {e}"[:160]
def exists(b, k):
    a = ans(c.head_object, Bucket=b, Key=k)
    return "exists" if a == "200" else "absent" if a.startswith("404") else a
def newb(**kw):
    b = f"probe-{uuid.uuid4().hex[:12]}"; c.create_bucket(Bucket=b, **kw); return b
def mpu(b, k, body):
    u = c.create_multipart_upload(Bucket=b, Key=k)["UploadId"]
    e = c.upload_part(Bucket=b, Key=k, UploadId=u, PartNumber=1, Body=body)["ETag"]
    return dict(Bucket=b, Key=k, UploadId=u, MultipartUpload={"Parts": [{"PartNumber": 1, "ETag": e}]})

b = newb()
# --- repeated requests
a = mpu(b, "m1", b"one")
r = out["repeat"] = {}
r["complete, first"] = ans(c.complete_multipart_upload, **a)
r["complete, repeated"] = ans(c.complete_multipart_upload, **a)
a = mpu(b, "m2", b"old"); ans(c.complete_multipart_upload, **a); c.put_object(Bucket=b, Key="m2", Body=b"new")
r["complete repeated after an overwrite"] = ans(c.complete_multipart_upload, **a)
r["  body afterwards"] = c.get_object(Bucket=b, Key="m2")["Body"].read().decode()
a = mpu(b, "m3", b"old"); ans(c.complete_multipart_upload, **a); c.delete_object(Bucket=b, Key="m3")
r["complete repeated after a delete"] = ans(c.complete_multipart_upload, **a)
r["  object afterwards"] = exists(b, "m3")
a = mpu(b, "m4", b"x"); k = {x: a[x] for x in ("Bucket", "Key", "UploadId")}
r["abort, first"] = ans(c.abort_multipart_upload, **k); r["abort, repeated"] = ans(c.abort_multipart_upload, **k)
r["complete after abort"] = ans(c.complete_multipart_upload, **a)
r["create-only PUT, first"] = ans(c.put_object, Bucket=b, Key="n1", Body=b"x", IfNoneMatch="*")
r["create-only PUT, repeated"] = ans(c.put_object, Bucket=b, Key="n1", Body=b"x", IfNoneMatch="*")
e0 = c.put_object(Bucket=b, Key="n2", Body=b"v1")["ETag"]
r["replace-if-match PUT, first"] = ans(c.put_object, Bucket=b, Key="n2", Body=b"v2", IfMatch=e0)
r["replace-if-match PUT, repeated"] = ans(c.put_object, Bucket=b, Key="n2", Body=b"v2", IfMatch=e0)
r["replace-if-match on a missing key"] = ans(c.put_object, Bucket=b, Key="nope", Body=b"v2", IfMatch=e0)
r["delete, first"] = ans(c.delete_object, Bucket=b, Key="n1"); r["delete, repeated"] = ans(c.delete_object, Bucket=b, Key="n1")
r["delete-if-match, wrong ETag"] = ans(c.delete_object, Bucket=b, Key="n2", IfMatch=e0); r["  object after wrong-ETag delete"] = exists(b, "n2")
r["create bucket again"] = ans(c.create_bucket, Bucket=b)

# --- races: at most one winner
def race(n, fn):
    res, gate = [None] * n, threading.Barrier(n); cs = [client() for _ in range(n)]
    for x in cs: x.head_bucket(Bucket=b)
    def run(i): gate.wait(); res[i] = fn(cs[i], i)
    ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    [t.start() for t in ts]; [t.join() for t in ts]; return res
ROUNDS, N = 40, 8
def tally(make):
    two = zero = 0; codes = {}
    for q in range(ROUNDS):
        rs = race(N, make(q)); w = rs.count("200"); two += w > 1; zero += w == 0
        for x in rs: codes[x] = codes.get(x, 0) + 1
    return {"rounds": ROUNDS, "writers": N, "rounds with 2+ winners": two, "rounds with no winner": zero, "answers": codes}
def mk_create(q): return lambda cl, i: ans(cl.put_object, Bucket=b, Key=f"race{q}", Body=f"w{i}".encode(), IfNoneMatch="*")
def mk_replace(q):
    e = c.put_object(Bucket=b, Key=f"cas{q}", Body=b"base")["ETag"]
    return lambda cl, i: ans(cl.put_object, Bucket=b, Key=f"cas{q}", Body=f"w{i}".encode(), IfMatch=e)
def mk_complete(q):
    ups = [mpu(b, f"mrace{q}", f"w{i}".encode()) for i in range(N)]
    return lambda cl, i: ans(cl.complete_multipart_upload, **ups[i], IfNoneMatch="*")
out["race"] = {"create-only PUT": tally(mk_create), "replace-if-match PUT": tally(mk_replace), "create-only multipart": tally(mk_complete)}

# --- listing order and odd keys
o = newb()
keys = ["a", "a-b", "a.b", "a/b", "a0", "B", "ab", "é", "z", "\ufffd", "\U00010000", "a b", "a+b", "a%b"]
put = {k: ans(c.put_object, Bucket=o, Key=k, Body=b"x") for k in keys}
def listall(bk, **kw): return [x["Key"] for p in c.get_paginator("list_objects_v2").paginate(Bucket=bk, PaginationConfig={"PageSize": 3}, **kw) for x in p.get("Contents", [])]
want = sorted((k for k in keys if put[k] == "200"), key=lambda s: s.encode())
try: got = listall(o)
except Exception as e: got = [f"{type(e).__name__}: {e}"[:200]]
out["order"] = {"byte order": got == want, "got": got, "want": want, "refused": {k: v for k, v in put.items() if v != "200"}}
odd = {}
for k in ["dir/", "a//b", "/lead", "a/./b", "a/../b", "..", "trail ", "nl\nx", "ctl\x01x", "k" * 1024, "k" * 1025, "s/" * 200 + "x", "n" * 300]:
    bk = newb(); label = k if len(k) < 20 else f"{k[:4]}... ({len(k)} bytes)"
    p = ans(c.put_object, Bucket=bk, Key=k, Body=b"odd")
    if p == "200":
        try:
            g = c.get_object(Bucket=bk, Key=k)["Body"].read() == b"odd"; l = listall(bk) == [k]
            p = "ok" if g and l else f"stored, but read={g} listed exactly={l}"
        except Exception as e: p = f"stored, then {type(e).__name__}: {e}"[:160]
    odd[label] = p
bk = newb(); s = [ans(c.put_object, Bucket=bk, Key=x, Body=x.encode()) for x in ("p", "p/q", "p/q/r")]
odd["p, p/q and p/q/r together"] = "ok" if s == ["200"] * 3 and listall(bk) == ["p", "p/q", "p/q/r"] else str(s)
out["odd keys"] = odd

# --- integrity
i = out["integrity"] = {}
crc = lambda d: base64.b64encode(zlib.crc32(d).to_bytes(4, "big")).decode()
i["wrong CRC32"] = ans(c.put_object, Bucket=b, Key="bad1", Body=b"data", ChecksumCRC32=crc(b"other")); i["  object afterwards"] = exists(b, "bad1")
i["wrong Content-MD5"] = ans(c.put_object, Bucket=b, Key="bad2", Body=b"data", ContentMD5=base64.b64encode(b"0" * 16).decode())
i["wrong CRC64NVME"] = ans(c.put_object, Bucket=b, Key="bad3", Body=b"data", ChecksumCRC64NVME="AAAAAAAAAAA=")
c.put_object(Bucket=b, Key="ck", Body=b"data")
h = c.head_object(Bucket=b, Key="ck", ChecksumMode="ENABLED"); i["checksums kept from a default SDK upload"] = sorted(k for k in h if k.startswith("Checksum"))
r = c.complete_multipart_upload(**mpu(b, "pn", b"x"))
i["GET partNumber past the end"] = ans(c.get_object, Bucket=b, Key="pn", PartNumber=9)
i["part number 10001"] = ans(c.upload_part, **{x: v for x, v in mpu(b, "pz", b"x").items() if x != "MultipartUpload"}, PartNumber=10001, Body=b"x")
json.dump({"server": name, **out}, sys.stdout, indent=1, ensure_ascii=True)
