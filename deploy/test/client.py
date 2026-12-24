"""A real S3 client against an installed s0, over HTTPS.

client.py URL CA write FILE     writes objects and notes their hashes in FILE
client.py URL CA verify FILE    all of them are there, unchanged
client.py URL CA load FILE      writes small objects until it is killed or s0 is gone. Notes each confirmed one.
                                With LOAD_SECONDS it goes on after errors, until that time is over
The key comes from AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY.
"""
import hashlib, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

url, ca, what, notes = sys.argv[1:]
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"  # the server is always on this computer
s3 = boto3.client("s3", endpoint_url=url, verify=ca, region_name="us-east-1",
                  config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 1}, connect_timeout=5, read_timeout=30))
# Names that a proxy might tidy up, which would break the signature or reach another object.
NAMES = ["plain", "a/b/c", "a//b", "a/", "with space", "plus+plus", "per%cent", "%2F", "a%2Fb", "q?x=1&y=2", "hash#x", "é/ü/漢字",
         "semi;colon", "(paren)!*'", "tilde~", "a/./b", "a/../b", "back\\slash", 'quo"te', "x" * 1000]


def digest(b): return hashlib.sha256(b).hexdigest()


if what == "write":
    done = {}
    s3.create_bucket(Bucket="deploy")
    for i, n in enumerate(NAMES):
        body = os.urandom(1000 * i)  # the first one is empty
        try:
            s3.put_object(Bucket="deploy", Key=n, Body=body, ContentType="text/x-test", Metadata={"n": str(i)})
        except ClientError as e:
            print(f"  refused {n[:30]!r}: {e}")
            continue
        done[n] = digest(body)
    big = os.urandom(20 << 20)
    up = s3.create_multipart_upload(Bucket="deploy", Key="big")["UploadId"]
    parts = [{"PartNumber": k + 1, "ETag": s3.upload_part(Bucket="deploy", Key="big", UploadId=up, PartNumber=k + 1, Body=big[k * (8 << 20):(k + 1) * (8 << 20)])["ETag"]} for k in range(3)]
    s3.complete_multipart_upload(Bucket="deploy", Key="big", UploadId=up, MultipartUpload={"Parts": parts})
    done["big"] = digest(big)
    got = s3.get_object(Bucket="deploy", Key="big", Range="bytes=8388000-8389000")["Body"].read()
    assert got == big[8388000:8389001], "range"
    json.dump(done, open(notes, "w"))
    print(f"wrote {len(done)} objects")
elif what == "verify":
    done = json.load(open(notes))
    for n, want in done.items():
        assert digest(s3.get_object(Bucket="deploy", Key=n)["Body"].read()) == want, n
    listed = {o["Key"] for p in s3.get_paginator("list_objects_v2").paginate(Bucket="deploy") for o in p.get("Contents", [])}
    assert set(done) <= listed, set(done) - listed
    if os.path.exists(notes + ".load"):
        kept = open(notes + ".load").read().split()
        with ThreadPoolExecutor(8) as pool:
            for k, got in zip(kept, pool.map(lambda k: s3.get_object(Bucket="deploy", Key=k)["Body"].read(), kept)):
                assert got == k.encode(), k
        print(f"found all {len(kept)} confirmed writes from under load")
    print(f"found all {len(done)} objects")
elif what == "load":
    end = time.time() + float(os.environ.get("LOAD_SECONDS", 0))
    failed, done, longest, last = 0, 0, 0, time.time()
    with open(notes + ".load", "a", buffering=1) as f:
        for i in range(10**9):
            k = f"load-{os.getpid()}-{i}"
            try:
                s3.put_object(Bucket="deploy", Key=k, Body=k.encode())
            except Exception as e:
                failed += 1
                if time.time() >= end:
                    print(f"load ended after {done} confirmed writes: {type(e).__name__}")
                    break
                continue
            f.write(k + "\n")
            done += 1
            longest, last = max(longest, time.time() - last), time.time()
            if "LOAD_SECONDS" in os.environ and last >= end:
                print(f"{done} confirmed writes, {failed} errors, longest pause {longest:.1f} s")
                break
