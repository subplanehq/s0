"""pytest plugin for s0 spike 8: record markers, and let cleanup work on servers
without ListObjectVersions (Garage). Test bodies and assertions are untouched."""
import json, os
from botocore.exceptions import ClientError
import s3tests.functional as f
_orig = f.list_versions
def list_versions(client, bucket, batch_size):
    try:
        yield from _orig(client, bucket, batch_size)
    except ClientError as e:
        if e.response["Error"]["Code"] != "NotImplemented": raise
        while True:
            c = client.list_objects_v2(Bucket=bucket, MaxKeys=batch_size).get("Contents", [])
            if not c: break
            yield [{"Key": o["Key"]} for o in c]
f.list_versions = list_versions
def pytest_collection_modifyitems(items):
    p = os.environ.get("MARKS_OUT")
    if p:
        json.dump({i.nodeid: sorted({m.name for m in i.iter_markers()}) for i in items}, open(p, "w"), indent=0)

import pytest
@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    """New bucket prefix per test, so one bucket a server can't delete doesn't
    fail every later test on the same worker (seen on MinIO in the first attempt)."""
    if getattr(f, "prefix", None):
        f.prefix = f.choose_bucket_prefix(template=f.prefix.split("-")[0] + "-{random}-")
