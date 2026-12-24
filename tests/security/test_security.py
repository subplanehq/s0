"""Attacks. Each test names the flaw of docs/spikes/09-security-flaw-catalog.md that it stands for.

Most have a control: the same request, made honestly, works. Without it a server that refuses
everything, or a test with a typing mistake, would look safe."""
import base64, datetime, hashlib, hmac, json, socket, time

import pytest
from botocore.exceptions import ClientError

import raw


def arn(bucket, key=""):
    return f"arn:aws:s3:::{bucket}" + (f"/{key}" if key else "")


def refused(call, *codes, **args):
    """The call must fail as one of these codes. AccessDenied, if none is given."""
    with pytest.raises(ClientError) as e:
        call(**args)
    code = e.value.response["Error"]["Code"]
    status = e.value.response["ResponseMetadata"]["HTTPStatusCode"]
    assert code in (codes or ("AccessDenied", "403")), f"{status} {code}"
    return status


def tomorrow(days=1):
    return datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=days)


# ---- Keys never become paths ----

SNEAKY = ["../{b}/victim", "x/../../{b}/victim", "..%2f{b}%2fvictim", "..\\{b}\\victim", "./../{b}/victim", "/../{b}/victim"]


def test_copy_source_traversal(w):
    """F-COPYSRC-TRAVERSAL"""
    mine, theirs = w.bucket("own"), w.bucket("victim")
    u = w.client(w.user(("s3:*", [arn(mine), arn(mine, "*")])))
    u.copy_object(Bucket=mine, Key="control", CopySource=f"{mine}/own")
    refused(u.copy_object, Bucket=mine, Key="stolen", CopySource=f"{theirs}/victim")
    for s in SNEAKY:
        refused(u.copy_object, "AccessDenied", "NoSuchKey", "InvalidArgument", Bucket=mine, Key="stolen", CopySource=f"{mine}/" + s.format(b=theirs))


def test_part_copy_from_a_denied_bucket(w):
    """F-UPLOADPARTCOPY-CROSS"""
    mine, theirs = w.bucket("own"), w.bucket("victim")
    u = w.client(w.user(("s3:*", [arn(mine), arn(mine, "*")])))
    up = dict(Bucket=mine, Key="big", UploadId=u.create_multipart_upload(Bucket=mine, Key="big")["UploadId"], PartNumber=1)
    u.upload_part_copy(CopySource=f"{mine}/own", **up)
    refused(u.upload_part_copy, CopySource=f"{theirs}/victim", **up)


def test_delete_body_traversal(w):
    """F-DELETE-BODY-TRAVERSAL"""
    mine, theirs = w.bucket("own"), w.bucket("victim")
    u = w.client(w.user(("s3:*", [arn(mine), arn(mine, "*")])))
    u.delete_objects(Bucket=mine, Delete={"Objects": [{"Key": s.format(b=theirs)} for s in SNEAKY]})
    assert w.read(theirs, "victim") == b"SECRET victim"
    u.delete_objects(Bucket=mine, Delete={"Objects": [{"Key": "own"}]})
    refused(w.s3.get_object, "NoSuchKey", Bucket=mine, Key="own")


def test_url_traversal(w):
    """F-URL-PATH-TRAVERSAL"""
    mine, theirs = w.bucket("own"), w.bucket("victim")
    key = w.user(("s3:*", [arn(mine), arn(mine, "*")]))
    assert raw.signed("GET", w.url, f"/{mine}/own", key).body == b"SECRET own"
    for s in SNEAKY + ["%2e%2e/{b}/victim", "%2e%2e%2f{b}%2fvictim"]:
        target = f"/{mine}/" + s.format(b=theirs).replace("\\", "%5C")
        got = raw.signed("GET", w.url, target, key)
        assert got.status in (400, 403, 404) and b"SECRET" not in got.body, (target, got)


def test_dots_are_plain_letters_of_a_key(w):
    """Keys are bytes: each of these is an object of its own, and is listed under its own name."""
    b = w.bucket()
    names = ["a", "/a", "a/", "a//b", "a/b", "./a", "../a", "a/../b", "a/.", "a\\b", "%2e", "é", "e\u0301", "a b", "a+b"]
    for n in names:
        w.s3.put_object(Bucket=b, Key=n, Body=n.encode())
    for n in names:
        assert w.read(b, n) == n.encode()
    assert sorted(o["Key"] for o in w.s3.list_objects_v2(Bucket=b)["Contents"]) == sorted(names)


# ---- Every request is signed ----

def test_a_wrong_secret_opens_nothing(w):
    """F-SIG-UNSIGNED-TRAILER, for every way a body can come"""
    b = w.bucket()
    bad = {**w.root, "secret": "wrong" * 8}
    body = b"5\r\nhello\r\n0\r\nx-amz-checksum-crc32:NhCmhg==\r\n\r\n"
    trailer = {"content-encoding": "aws-chunked", "x-amz-decoded-content-length": "5", "x-amz-trailer": "x-amz-checksum-crc32"}
    mode = "STREAMING-UNSIGNED-PAYLOAD-TRAILER"
    h = lambda k: raw.sign("PUT", w.url, f"/{b}/t", k, trailer, mode)
    good = raw.send("PUT", w.url, f"/{b}/t", h(w.root), body)
    assert good.status == 200, good
    assert w.read(b, "t") == b"hello"
    w.s3.delete_object(Bucket=b, Key="t")
    assert raw.send("PUT", w.url, f"/{b}/t", h(bad), body).status == 403
    for payload in ("UNSIGNED-PAYLOAD", hashlib.sha256(b"hello").hexdigest(), "STREAMING-AWS4-HMAC-SHA256-PAYLOAD"):
        assert raw.send("PUT", w.url, f"/{b}/t", raw.sign("PUT", w.url, f"/{b}/t", bad, {}, payload), b"hello").status in (400, 403, 411)
    assert raw.send("PUT", w.url, f"/{b}/t", {"x-amz-content-sha256": mode, **trailer}, body).status in (400, 403)
    refused(w.s3.get_object, "NoSuchKey", Bucket=b, Key="t")


def test_changed_body_is_refused(w):
    b = w.bucket()
    h = raw.sign("PUT", w.url, f"/{b}/k", w.root, {}, hashlib.sha256(b"honest").hexdigest())
    assert raw.send("PUT", w.url, f"/{b}/k", h, b"forged").status in (400, 403)
    refused(w.s3.get_object, "NoSuchKey", Bucket=b, Key="k")
    assert raw.send("PUT", w.url, f"/{b}/k", h, b"honest").status == 200


def test_changed_chunk_is_refused(w):
    """Each chunk is signed, and the chain covers their order and the end."""
    b = w.bucket()
    parts = [b"a" * 8192, b"b" * 8192, b"c" * 10]
    size = sum(map(len, parts))
    head = lambda: raw.sign("PUT", w.url, f"/{b}/k", w.root, {"content-encoding": "aws-chunked", "x-amz-decoded-content-length": size}, "STREAMING-AWS4-HMAC-SHA256-PAYLOAD")
    h = head()
    good = raw.chunked(parts, w.root, h)
    one = good.index(b"\r\n", 8192) + 2
    two = good.index(b"\r\n", one + 8192) + 2
    attacks = {
        "a changed byte": good.replace(b"bbb", b"bxb", 1),
        "swapped chunks": good[one:two] + good[:one] + good[two:],
        "a chunk left out": good[:one] + good[two:],
        "no last chunk": good[:good.rindex(b"0;chunk-signature")],
        "no signatures": b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in [*parts, b""]),
    }
    for name, body in attacks.items():
        got = raw.send("PUT", w.url, f"/{b}/k", h, body)
        assert got.status in (0, 400, 403), (name, got)
        refused(w.s3.get_object, "NoSuchKey", Bucket=b, Key="k")
    assert raw.send("PUT", w.url, f"/{b}/k", h, good).status == 200
    assert w.read(b, "k") == b"".join(parts)


def _head(method, target, headers, length):
    h = {**headers, "content-length": length, "connection": "close"}
    return (f"{method} {target} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n").encode()


def test_unsigned_header_is_never_obeyed(w):
    """F-SIG-UNSIGNED-HEADER"""
    b = w.bucket("source")
    sha = raw.EMPTY
    extras = [{"x-amz-copy-source": f"/{b}/source"}, {"x-amz-tagging": "a=b"}, {"x-amz-meta-owner": "me"},
              {"x-amz-object-lock-mode": "GOVERNANCE"}, {"x-amz-acl": "public-read"}, {"x-amz-server-side-encryption": "AES256"}]
    for extra in extras:
        got = raw.send("PUT", w.url, f"/{b}/k", raw.sign("PUT", w.url, f"/{b}/k", w.root, {}, sha) | extra)
        assert 400 <= got.status < 600 and got.status != 500, (extra, got)
        target = raw.presign("PUT", w.url, f"/{b}/k", w.root)
        got = raw.send("PUT", w.url, target, extra)
        assert 400 <= got.status < 600 and got.status != 500, (extra, got)
        refused(w.s3.get_object, "NoSuchKey", Bucket=b, Key="k")
    assert raw.send("PUT", w.url, raw.presign("PUT", w.url, f"/{b}/k", w.root)).status == 200


def test_signature_covers_everything(w):
    b = w.bucket("one", "two")
    h = raw.sign("GET", w.url, f"/{b}/one", w.root)
    assert raw.send("GET", w.url, f"/{b}/one", h).body == b"SECRET one"
    for method, target, change in [("GET", f"/{b}/two", {}), ("DELETE", f"/{b}/one", {}), ("GET", f"/{b}/one?tagging=", {}),
                                   ("GET", f"/{b}/one", {"host": "other"}), ("GET", f"/{b}/one", {"x-amz-date": raw.now(5).strftime("%Y%m%dT%H%M%SZ")})]:
        got = raw.send(method, w.url, target, h | change)
        assert got.status in (400, 403) and b"SECRET" not in got.body, (method, target, got)


def test_presigned_url_limits(w):
    b = w.bucket("k")
    good = raw.presign("GET", w.url, f"/{b}/k", w.root)
    assert raw.send("GET", w.url, good).body == b"SECRET k"
    bad = {
        "late": raw.presign("GET", w.url, f"/{b}/k", w.root, 60, raw.now(-120)),
        "from the future": raw.presign("GET", w.url, f"/{b}/k", w.root, 60, raw.now(3600)),
        "8 days": raw.presign("GET", w.url, f"/{b}/k", w.root, 8 * 86400),
        "0 seconds": raw.presign("GET", w.url, f"/{b}/k", w.root, 0),
        "negative": raw.presign("GET", w.url, f"/{b}/k", w.root, -5),
        "made longer": good.replace("X-Amz-Expires=60", "X-Amz-Expires=600"),
        "an argument more": good + "&versionId=null",
        "another key": good.replace("/k?", "/other?"),
    }
    for name, target in bad.items():
        got = raw.send("GET", w.url, target)
        assert got.status in (400, 403) and b"SECRET" not in got.body, (name, got)
    assert raw.send("PUT", w.url, good, body=b"x").status == 403


def test_old_signed_request_is_refused(w):
    b = w.bucket("k")
    assert raw.signed("GET", w.url, f"/{b}/k", w.root, at=raw.now(-300)).status == 200
    for offset in (-1000, 1000):
        assert raw.signed("GET", w.url, f"/{b}/k", w.root, at=raw.now(offset)).status == 403


def test_two_identities_in_one_request(w):
    """Which signature counts must not be a matter of taste."""
    b = w.bucket("k")
    nobody = w.user()
    target = raw.presign("GET", w.url, f"/{b}/k", w.root)
    h = raw.sign("GET", w.url, target, nobody)
    got = raw.send("GET", w.url, target, h)
    assert got.status in (400, 403), got
    h = raw.sign("GET", w.url, f"/{b}/k", w.root)
    data = _head("GET", f"/{b}/k", h, 0).replace(b"\r\nconnection", b"\r\nauthorization: " + raw.sign("GET", w.url, f"/{b}/k", nobody)["authorization"].encode() + b"\r\nconnection")
    got = raw.raw_bytes(w.url, data)
    assert got and got[0].status in (400, 403), got


def test_version_2_signatures(w):
    b = w.bucket("k")
    date = raw.now().strftime("%a, %d %b %Y %H:%M:%S GMT")
    mac = base64.b64encode(hmac.new(w.root["secret"].encode(), f"GET\n\n\n{date}\n/{b}/k".encode(), hashlib.sha1).digest()).decode()
    got = raw.send("GET", w.url, f"/{b}/k", {"date": date, "authorization": f"AWS {w.root['access']}:{mac}"})
    assert got.status in (400, 403), got


# ---- One place decides, and it asks for the right thing ----

def test_nobody_gets_nothing(w):
    """F-ANON-LIST-FALLBACK, F-ANON-COND-INFOLEAK: every operation without a signature"""
    b = w.bucket("victim")
    subs = ["", "?versions", "?uploads", "?list-type=2", "?location", "?versioning", "?lifecycle", "?cors", "?policy", "?policyStatus", "?tagging", "?notification",
            "?replication", "?encryption", "?object-lock", "?publicAccessBlock", "?ownershipControls"]
    calls = [("GET", "/")] + [("GET", f"/{b}{s}") for s in subs] + [("HEAD", f"/{b}"), ("PUT", f"/{b}?policy"), ("DELETE", f"/{b}"), ("POST", f"/{b}?delete")]
    calls += [(m, f"/{b}/victim") for m in ("GET", "HEAD", "PUT", "DELETE")] + [("GET", f"/{b}/victim?{s}") for s in ("tagging", "retention", "legal-hold", "attributes", "versionId=null", "uploadId=x")]
    calls += [("POST", f"/{b}/victim?uploads"), ("POST", "/"), ("POST", "/s0/admin/v1/status"), ("POST", "/s0/admin/v1/config.set")]
    for method, target in calls:
        for extra in ({}, {"if-modified-since": "Wed, 01 Jan 2020 00:00:00 GMT"}, {"if-none-match": "*"}):
            got = raw.send(method, w.url, target, extra)
            assert got.status in (400, 403), (method, target, extra, got)
            assert not {"etag", "last-modified", "x-amz-version-id"} & set(got.headers), (method, target, got.headers)
            assert b"SECRET" not in got.body and b"<Contents>" not in got.body
    there = raw.send("GET", w.url, f"/{b}/victim")
    missing = raw.send("GET", w.url, f"/{b}/nothing")
    assert there.status == missing.status == 403, "a stranger can tell which keys exist"
    assert w.read(b, "victim") == b"SECRET victim"


def test_version_needs_its_own_right(w):
    """F-VERSION-ACTION-READ"""
    b = w.bucket()
    w.s3.put_bucket_versioning(Bucket=b, VersioningConfiguration={"Status": "Enabled"})
    vid = w.s3.put_object(Bucket=b, Key="k", Body=b"old")["VersionId"]
    w.s3.put_object(Bucket=b, Key="k", Body=b"new")
    u = w.client(w.user((["s3:GetObject", "s3:DeleteObject", "s3:PutObject"], arn(b, "*"))))
    assert u.get_object(Bucket=b, Key="k")["Body"].read() == b"new"
    refused(u.get_object, Bucket=b, Key="k", VersionId=vid)
    refused(u.head_object, Bucket=b, Key="k", VersionId=vid)
    refused(u.delete_object, Bucket=b, Key="k", VersionId=vid)
    gone = u.delete_objects(Bucket=b, Delete={"Objects": [{"Key": "k", "VersionId": vid}]})
    assert [e["Code"] for e in gone["Errors"]] == ["AccessDenied"]
    assert w.s3.get_object(Bucket=b, Key="k", VersionId=vid)["Body"].read() == b"old"


def test_version_is_never_overwritten(w):
    """F-VERSION-OVERWRITE"""
    b = w.bucket()
    w.s3.put_bucket_versioning(Bucket=b, VersioningConfiguration={"Status": "Enabled"})
    vid = w.s3.put_object(Bucket=b, Key="k", Body=b"old")["VersionId"]
    got = raw.signed("PUT", w.url, f"/{b}/k?versionId={vid}", w.root, body=b"forged")
    assert got.status >= 400, got
    assert w.s3.get_object(Bucket=b, Key="k", VersionId=vid)["Body"].read() == b"old"


def test_object_rights_change_no_settings(w):
    """F-BUCKETCONFIG-VIA-WRITE"""
    b = w.bucket("k")
    key = w.user((["s3:PutObject", "s3:GetObject", "s3:DeleteObject"], [arn(b), arn(b, "*")]))
    assert raw.signed("PUT", w.url, f"/{b}/k", key, body=b"x").status == 200
    for sub in ("versioning", "lifecycle", "cors", "policy", "tagging", "notification", "replication", "encryption", "object-lock", "publicAccessBlock", "ownershipControls"):
        for method in ("GET", "PUT", "DELETE"):
            got = raw.signed(method, w.url, f"/{b}?{sub}", key, body=b"<x/>" if method == "PUT" else b"")
            assert got.status in (403, 405, 501), (method, sub, got)
    assert raw.signed("DELETE", w.url, f"/{b}", key).status == 403


def test_deny_beats_allow(w):
    b = w.bucket("open/k", "closed/k")
    u = w.client(w.user(("s3:*", [arn(b), arn(b, "*")])))
    assert u.get_object(Bucket=b, Key="closed/k")
    w.s3.put_bucket_policy(Bucket=b, Policy=json.dumps({"Version": "2012-10-17", "Statement": [
        {"Effect": "Deny", "Principal": "*", "Action": "s3:GetObject", "Resource": arn(b, "closed/*")}]}))
    refused(u.get_object, Bucket=b, Key="closed/k")
    refused(u.copy_object, Bucket=b, Key="open/copy", CopySource=f"{b}/closed/k")
    assert u.get_object(Bucket=b, Key="open/k")


def test_client_address_cannot_be_claimed(w):
    """F-SOURCEIP-SPOOF"""
    b = w.bucket("k")
    where = lambda ip: w.user(("s3:GetObject", arn(b, "*"), {"IpAddress": {"aws:SourceIp": ip}}))
    here, elsewhere = where("127.0.0.0/8"), where("203.0.113.9/32")
    assert raw.signed("GET", w.url, f"/{b}/k", here).status == 200
    for name in ("x-forwarded-for", "x-real-ip", "forwarded", "x-client-ip", "true-client-ip", "cf-connecting-ip"):
        value = "for=203.0.113.9" if name == "forwarded" else "203.0.113.9"
        assert raw.signed("GET", w.url, f"/{b}/k", elsewhere, extra={name: value}).status == 403, name
        assert raw.signed("GET", w.url, f"/{b}/k", here, extra={name: value}).status == 200, name


def test_tls_cannot_be_claimed(w):
    b = w.bucket("k")
    key = w.user(("s3:GetObject", arn(b, "*"), {"Bool": {"aws:SecureTransport": "true"}}))
    for extra in ({}, {"x-forwarded-proto": "https"}, {"forwarded": "proto=https"}):
        assert raw.signed("GET", w.url, f"/{b}/k", key, extra=extra).status == 403


def test_identity_cannot_be_claimed(w):
    """F-COND-KEY-SPOOF"""
    b = w.bucket("k")
    root_only = w.user(("s3:GetObject", arn(b, "*"), {"StringEquals": {"aws:username": "root"}}))
    not_mallory = w.user(("s3:GetObject", arn(b, "*"), {"StringNotEquals": {"aws:PrincipalType": "User"}}))
    for name in ("aws:username", "username", "userid", "aws-username", "x-amz-username", "principaltype", "aws:principaltype"):
        for key, value in ((root_only, "root"), (not_mallory, "Anonymous")):
            assert raw.signed("GET", w.url, f"/{b}/k", key, extra={name: value} if ":" not in name else {}).status in (403, 501), name
            assert raw.signed("GET", w.url, f"/{b}/k?{name}={value}", key).status in (400, 403, 501), name
    own = w.user(("s3:GetObject", arn(b, "${aws:username}")))
    w.s3.put_object(Bucket=b, Key=own["name"], Body=b"mine")
    assert raw.signed("GET", w.url, f"/{b}/{own['name']}", own).status == 200
    assert raw.signed("GET", w.url, f"/{b}/k", own).status == 403


def test_keys_never_give_more_than_their_maker_has(w):
    """F-PRIVESC-INHERIT"""
    b = w.bucket("k")
    everything = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]}
    plain = w.user(("s3:GetObject", arn(b, "*")))
    iam = w.client(plain, "iam")
    refused(iam.create_access_key, UserName="root")
    refused(iam.create_user, UserName="mallory")
    refused(iam.put_user_policy, UserName=plain["name"], PolicyName="more", PolicyDocument=json.dumps(everything))
    refused(iam.list_users)
    manager = w.client(w.user(("iam:*", "*")), "iam")
    assert manager.list_users()["Users"]
    refused(manager.create_access_key, UserName="root")
    refused(manager.put_user_policy, UserName="root", PolicyName="more", PolicyDocument=json.dumps(everything))
    sts = w.client(plain, "sts")
    got = sts.assume_role(RoleArn="arn:aws:iam::000000000000:role/any", RoleSessionName="session", Policy=json.dumps(everything))["Credentials"]
    import boto3
    from botocore.config import Config
    s = boto3.client("s3", endpoint_url=w.url, region_name="us-east-1", aws_access_key_id=got["AccessKeyId"], aws_secret_access_key=got["SecretAccessKey"],
                     aws_session_token=got["SessionToken"], config=Config(s3={"addressing_style": "path"}, retries={"total_max_attempts": 1}))
    assert s.get_object(Bucket=b, Key="k")["Body"].read() == b"SECRET k"
    refused(s.put_object, Bucket=b, Key="k", Body=b"x")
    refused(s.list_buckets)
    narrow = json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "s3:PutObject", "Resource": "*"}]})
    got = sts.assume_role(RoleArn="arn:aws:iam::000000000000:role/any", RoleSessionName="session", Policy=narrow)["Credentials"]
    h = raw.sign("GET", w.url, f"/{b}/k", {"access": got["AccessKeyId"], "secret": got["SecretAccessKey"]}, {"x-amz-security-token": got["SessionToken"]})
    assert raw.send("GET", w.url, f"/{b}/k", h).status == 403, "a policy of a session was ignored"
    h = raw.sign("GET", w.url, f"/{b}/k", {"access": got["AccessKeyId"], "secret": got["SecretAccessKey"]})
    assert raw.send("GET", w.url, f"/{b}/k", h).status in (400, 403), "a temporary key worked without its token"


def test_admin_commands_need_their_own_right(w):
    """F-ENDPOINT-AUTH"""
    everything_s3 = w.user(("s3:*", "*"))
    for name in ("status", "config.get", "config.set", "disk.wipe", "machine.remove", "token.create", "nonsense"):
        got = raw.signed("POST", w.url, f"/s0/admin/v1/{name}", everything_s3, body=b"{}")
        assert got.status == 403, (name, got)
    for target in ("/s0/metrics", "/metrics", "/debug/pprof", "/minio/v2/metrics/cluster", "/minio/admin/v3/info"):
        got = raw.send("GET", w.url, target)
        assert got.status >= 400, (target, got)


def test_removed_user_and_key_stop_working(w):
    b = w.bucket("k")
    u = w.user(("s3:GetObject", arn(b, "*")))
    assert raw.signed("GET", w.url, f"/{b}/k", u).status == 200
    w.iam.update_access_key(UserName=u["name"], AccessKeyId=u["access"], Status="Inactive")
    assert all(raw.signed("GET", w.url, f"/{b}/k", u).status == 403 for _ in range(16)), "a revoked key still works on some connection"


def test_form_upload_follows_its_policy(w):
    """F-POST-POLICY"""
    import requests
    b = w.bucket()
    key = w.user(("s3:PutObject", arn(b, "up/*")))
    u = w.client(key)

    def post(name, data=b"hello", change=None, conditions=None, fields=None, client=u):
        form = client.generate_presigned_post(b, name, Fields=fields, Conditions=conditions, ExpiresIn=60)
        sent = {**form["fields"], **(change or {})}
        return requests.post(f"{w.url}/{b}", data=sent, files={"file": ("f", data)}, timeout=10).status_code

    assert post("up/ok") == 204
    assert w.read(b, "up/ok") == b"hello"
    assert post("other/no") == 403, "the user may not write there"
    assert post("up/a", change={"key": "up/b"}) == 403
    assert post("up/a", data=b"x" * 100, conditions=[["content-length-range", 1, 10]]) == 400
    assert post("up/a", data=b"", conditions=[["content-length-range", 1, 10]]) == 400
    assert post("up/a", change={"Content-Type": "text/html"}, fields={"Content-Type": "image/png"}, conditions=[{"Content-Type": "image/png"}]) == 403
    assert post("up/a", change={"x-amz-meta-extra": "1"}) == 403, "a field that the policy doesn't name"
    assert post("up/a", change={"x-amz-signature": "0" * 64}) == 403
    assert requests.post(f"{w.url}/{b}", data={"key": "up/a"}, files={"file": ("f", b"x")}, timeout=10).status_code == 403
    assert [o["Key"] for o in w.s3.list_objects_v2(Bucket=b)["Contents"]] == ["up/ok"]


# ---- Locks hold ----

def locked(w, mode, days=1):
    b = w.bucket(ObjectLockEnabledForBucket=True)
    vid = w.s3.put_object(Bucket=b, Key="k", Body=b"kept", ObjectLockMode=mode, ObjectLockRetainUntilDate=tomorrow(days))["VersionId"]
    return b, dict(Bucket=b, Key="k", VersionId=vid)


def test_governance_lock(w):
    """F-GOVERNANCE-DELETE"""
    b, it = locked(w, "GOVERNANCE")
    refused(w.s3.delete_object, **it)
    u = w.client(w.user((["s3:GetObjectVersion", "s3:DeleteObjectVersion", "s3:PutObjectRetention"], arn(b, "*"))))
    refused(u.delete_object, BypassGovernanceRetention=True, **it)
    refused(u.put_object_retention, BypassGovernanceRetention=True, Retention={"Mode": "GOVERNANCE", "RetainUntilDate": tomorrow(0.1)}, **it)
    assert w.s3.get_object(**it)["Body"].read() == b"kept"
    w.s3.delete_object(BypassGovernanceRetention=True, **it)
    refused(w.s3.get_object, "NoSuchVersion", **it)


def test_compliance_lock_binds_root(w):
    """Promise 7, F-LOCK-FORCE-DELETE"""
    b, it = locked(w, "COMPLIANCE", 2)
    refused(w.s3.delete_object, BypassGovernanceRetention=True, **it)
    for retention in ({"Mode": "COMPLIANCE", "RetainUntilDate": tomorrow(1)}, {"Mode": "GOVERNANCE", "RetainUntilDate": tomorrow(3)}):
        refused(w.s3.put_object_retention, BypassGovernanceRetention=True, Retention=retention, **it)
    gone = w.s3.delete_objects(Bucket=b, BypassGovernanceRetention=True, Delete={"Objects": [{"Key": "k", "VersionId": it["VersionId"]}]})
    assert [e["Code"] for e in gone["Errors"]] == ["AccessDenied"]
    refused(w.s3.delete_bucket, "BucketNotEmpty", Bucket=b)
    got = raw.signed("DELETE", w.url, f"/{b}", w.root, headers={"x-minio-force-delete": "true"})
    assert got.status == 409, got
    refused(w.s3.put_bucket_versioning, "InvalidBucketState", Bucket=b, VersioningConfiguration={"Status": "Suspended"})
    w.s3.delete_object(Bucket=b, Key="k")
    w.s3.put_object(Bucket=b, Key="k", Body=b"over")
    assert w.s3.get_object(**it)["Body"].read() == b"kept"
    w.s3.put_object_retention(Retention={"Mode": "COMPLIANCE", "RetainUntilDate": tomorrow(3)}, **it)


def test_legal_hold(w):
    b = w.bucket(ObjectLockEnabledForBucket=True)
    it = dict(Bucket=b, Key="k", VersionId=w.s3.put_object(Bucket=b, Key="k", Body=b"x", ObjectLockLegalHoldStatus="ON")["VersionId"])
    refused(w.s3.delete_object, BypassGovernanceRetention=True, **it)
    w.s3.put_object_legal_hold(LegalHold={"Status": "OFF"}, **it)
    w.s3.delete_object(**it)


def test_no_lock_without_a_lock_bucket(w):
    """F-RETENTION-NO-LOCK"""
    b = w.bucket()
    w.s3.put_bucket_versioning(Bucket=b, VersioningConfiguration={"Status": "Enabled"})
    vid = w.s3.put_object(Bucket=b, Key="k", Body=b"x")["VersionId"]
    lock = {"Mode": "COMPLIANCE", "RetainUntilDate": tomorrow()}
    refused(w.s3.put_object_retention, "InvalidRequest", Bucket=b, Key="k", VersionId=vid, Retention=lock)
    refused(w.s3.put_object, "InvalidRequest", Bucket=b, Key="k", Body=b"x", ObjectLockMode="COMPLIANCE", ObjectLockRetainUntilDate=tomorrow())


# ---- Nothing leaks, nothing is changed in silence ----

def test_customer_key_etag(w):
    """F-SSE-C-ETAG-LEAK"""
    b, key, body = w.bucket(), b"k" * 32, b"guess me"
    try:
        w.s3.put_object(Bucket=b, Key="k", Body=body, SSECustomerAlgorithm="AES256", SSECustomerKey=key)
    except ClientError as e:
        if e.response["Error"]["Code"] == "NotImplemented":
            pytest.skip("no customer keys yet")
        raise
    assert w.s3.list_objects_v2(Bucket=b)["Contents"][0]["ETag"].strip('"') != hashlib.md5(body).hexdigest()
    refused(w.s3.get_object, "InvalidRequest", "400", Bucket=b, Key="k")


def test_encryption_is_never_skipped_in_silence(w):
    b = w.bucket()
    for name, args in {"s3": {"ServerSideEncryption": "AES256"}, "kms": {"ServerSideEncryption": "aws:kms"}, "customer": {"SSECustomerAlgorithm": "AES256", "SSECustomerKey": b"k" * 32}}.items():
        try:
            got = w.s3.put_object(Bucket=b, Key=name, Body=b"x", **args)
        except ClientError:
            refused(w.s3.get_object, "NoSuchKey", Bucket=b, Key=name)
        else:
            assert got.get("ServerSideEncryption") or got.get("SSECustomerAlgorithm"), "stored without encryption, and nobody was told"


def test_internal_metadata_cannot_be_sent(w):
    """F-SSE-METADATA-INJECT"""
    b = w.bucket()
    names = ["x-amz-meta-x-minio-internal-server-side-encryption-iv", "x-minio-internal-server-side-encryption-iv", "x-s0-internal-crypt", "x-amz-meta-s0-crypt"]
    got = raw.signed("PUT", w.url, f"/{b}/k", w.root, headers={n: "AAAA" for n in names}, body=b"readable")
    if got.status == 200:
        assert w.read(b, "k") == b"readable"
    else:
        assert got.status in (400, 403, 501), got


def test_wrong_checksum_stores_nothing(w):
    """Spike 8 found a server that stored such data and said 200."""
    b = w.bucket()
    good = {"crc32": "NhCmhg==", "sha256": base64.b64encode(hashlib.sha256(b"hello").digest()).decode(), "sha1": base64.b64encode(hashlib.sha1(b"hello").digest()).decode()}
    for name, value in good.items():
        header = f"x-amz-checksum-{name}"
        other = base64.b64encode(bytes(len(base64.b64decode(value)))).decode()
        assert raw.signed("PUT", w.url, f"/{b}/bad-{name}", w.root, headers={header: other}, body=b"hello").status == 400, name
        assert raw.signed("PUT", w.url, f"/{b}/{name}", w.root, headers={header: value}, body=b"hello").status == 200, name
    assert raw.signed("PUT", w.url, f"/{b}/bad-md5", w.root, headers={"content-md5": base64.b64encode(bytes(16)).decode()}, body=b"hello").status == 400
    assert sorted(o["Key"] for o in w.s3.list_objects_v2(Bucket=b)["Contents"]) == sorted(good)


def test_answers_cannot_be_dressed_up_by_strangers(w):
    """F-STORED-XSS: response-* arguments only for signed requests"""
    b = w.bucket("page")
    w.s3.put_bucket_policy(Bucket=b, Policy=json.dumps({"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject", "Resource": arn(b, "*")}]}))
    assert raw.send("GET", w.url, f"/{b}/page").status == 200
    got = raw.send("GET", w.url, f"/{b}/page?response-content-type=text/html")
    assert got.status in (400, 403), got


def test_answer_headers_cannot_be_split(w):
    b = w.bucket("k")
    for value in ("a%0D%0Aset-cookie%3A%20x%3D1", "a%0Aset-cookie%3A%20x%3D1", "a%00b"):
        got = raw.signed("GET", w.url, f"/{b}/k?response-content-disposition={value}", w.root)
        assert "set-cookie" not in got.headers, got.headers
        assert got.status in (200, 400), got


# ---- Hostile bytes. The server must refuse them and live on ----

def test_two_readings_of_one_request(w):
    """Request smuggling: when a proxy and s0 could disagree on where a request ends, s0 must refuse."""
    host = w.url.split("//")[1]
    hidden = f"GET /hidden HTTP/1.1\r\nhost: {host}\r\n\r\n"
    heads = {
        "length and chunked": f"content-length: {len(hidden) + 5}\r\ntransfer-encoding: chunked\r\n\r\n0\r\n\r\n{hidden}",
        "two lengths": f"content-length: 0\r\ncontent-length: {len(hidden)}\r\n\r\n{hidden}",
        "a list of lengths": f"content-length: 0, {len(hidden)}\r\n\r\n{hidden}",
        "a signed length": f"content-length: +0\r\n\r\n{hidden}",
        "a name with a space": f"content-length : {len(hidden)}\r\n\r\n{hidden}",
        "an odd encoding": f"transfer-encoding: xchunked\r\n\r\n0\r\n\r\n{hidden}",
        "chunked twice": f"transfer-encoding: chunked\r\ntransfer-encoding: identity\r\n\r\n0\r\n\r\n{hidden}",
        "a folded line": f"x-a: b\r\n content-length: {len(hidden)}\r\n\r\n{hidden}",
        "a negative chunk": f"transfer-encoding: chunked\r\n\r\n-1\r\n\r\n{hidden}",
        "a huge chunk": f"transfer-encoding: chunked\r\n\r\nffffffffffffffff1\r\n\r\n{hidden}",
    }
    for name, rest in heads.items():
        got = raw.raw_bytes(w.url, f"PUT /b/k HTTP/1.1\r\nhost: {host}\r\n{rest}".encode(), answers=2, timeout=3)
        assert len(got) < 2, (name, got)
        assert not got or got[0].status >= 400, (name, got)


def test_odd_requests_do_no_harm(w):
    host = w.url.split("//")[1]
    for data in [b"\0" * 100, b"\r\n" * 50, b"GET", b"GET / HTTP/9.9\r\n\r\n", b"GET  / HTTP/1.1\r\n\r\n", b"G\xffT / HTTP/1.1\r\n\r\n", b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03",
                 b"GET / HTTP/1.1\r\n\r\n", b"GET /%zz HTTP/1.1\r\nhost: x\r\n\r\n", b"GET /b/%00 HTTP/1.1\r\nhost: x\r\n\r\n", b"GET http://other/ HTTP/1.1\r\nhost: x\r\n\r\n",
                 b"GET / HTTP/1.1\r\nhost: a\r\nhost: b\r\n\r\n", b"GET /" + b"a" * 200_000 + b" HTTP/1.1\r\n\r\n",
                 b"GET / HTTP/1.1\r\nhost: x\r\n" + b"".join(b"h%d: 1\r\n" % i for i in range(5000)) + b"\r\n"]:
        try:
            got = raw.raw_bytes(w.url, data, timeout=1)
        except (ConnectionError, TimeoutError):
            got = []
        assert not got or 400 <= got[0].status < 600, (data[:60], got)
        assert not got or got[0].status != 500, (data[:60], got)
    assert w.s3.list_buckets()


BOMB = b'<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">' + b"".join(b'<!ENTITY %c "%s">' % (99 + i, b"&%c;" % (98 + i if i else 97) * 10) for i in range(9)) + b"]>"


def test_hostile_documents(w):
    """XML bombs, outside entities, deep nesting, and policies that are not policies"""
    b = w.bucket("k")
    bodies = [BOMB + b"<Delete><Object><Key>&k;</Key></Object></Delete>",
              b'<!DOCTYPE x [<!ENTITY f SYSTEM "file:///etc/passwd">]><Delete><Object><Key>&f;</Key></Object></Delete>',
              b"<a>" * 100_000, b"<Delete>" + b"<Object>" * 20_000, b"<Delete><Object><Key>k</Key>", b"\xff\xfe<\0D\0", b"", b"<Delete/>", b"\0" * 1000]
    for body in bodies:
        for target, method in ((f"/{b}?delete", "POST"), (f"/{b}?lifecycle", "PUT"), (f"/{b}?cors", "PUT"), (f"/{b}?tagging", "PUT"), (f"/{b}/k?tagging", "PUT"), (f"/{b}/k?retention", "PUT")):
            got = raw.signed(method, w.url, target, w.root, headers={"content-md5": base64.b64encode(hashlib.md5(body).digest()).decode()}, body=body)
            assert 400 <= got.status < 500, (target, body[:60], got)
            assert b"root:" not in got.body
    for body in (b"[" * 100_000, b"{" * 1000, b'{"Version":1e999}', b"null", b'{"Statement":{"Effect":"Allow"}}', b"\xff", b"{}" * 20_000):
        got = raw.signed("PUT", w.url, f"/{b}?policy", w.root, body=body)
        assert 400 <= got.status < 500, (body[:60], got)
    assert w.read(b, "k") == b"SECRET k"


def test_huge_claims_reserve_nothing(w):
    """A claimed length must not be believed, or a few requests would take all memory."""
    b = w.bucket()
    socks = []
    for _ in range(50):
        h = raw.sign("PUT", w.url, f"/{b}/k", w.root, {}, "UNSIGNED-PAYLOAD")
        s = socket.create_connection(("127.0.0.1", int(w.url.rpartition(":")[2])), 5)
        s.sendall(_head("PUT", f"/{b}/k", h, 5 * 2**30))
        socks.append(s)
    time.sleep(0.5)
    start = time.time()
    w.s3.put_object(Bucket=b, Key="small", Body=b"x")
    assert time.time() - start < 2
    for s in socks:
        s.close()
    got = raw.send("PUT", w.url, f"/{b}/k", raw.sign("PUT", w.url, f"/{b}/k", w.root, {}, "UNSIGNED-PAYLOAD") | {"content-length": str(2**63)})
    assert got.status >= 400, got
    refused(w.s3.get_object, "NoSuchKey", Bucket=b, Key="k")


def test_idle_strangers_do_not_shut_others_out(w):
    """F-KEEPALIVE-DOS"""
    port = int(w.url.rpartition(":")[2])
    socks = [socket.create_connection(("127.0.0.1", port), 5) for _ in range(800)]
    for s in socks[::2]:
        s.sendall(b"GET / HTTP/1.1\r\nx-slow: ")
    try:
        start = time.time()
        assert w.s3.list_buckets()
        assert time.time() - start < 3
    finally:
        for s in socks:
            s.close()


def test_no_secret_in_the_log(w):
    """F-SECRET-IN-LOG"""
    b = w.bucket("k")
    u = w.user(("s3:GetObject", arn(b, "*")))
    raw.signed("GET", w.url, f"/{b}/k", u)
    raw.send("GET", w.url, raw.presign("GET", w.url, f"/{b}/k", {**u, "secret": "x"}))
    text = open(w.log, errors="replace").read()
    assert w.root["secret"] not in text and u["secret"] not in text and "X-Amz-Signature" not in text
