"""Real clients doing their usual work. A program that isn't installed is skipped, and the run says so."""
import json, pathlib, socket, threading

from boto3.s3.transfer import TransferConfig
from conftest import same


def test_aws(c, tree):
    c.need("aws")
    b = f"s3://{c.bucket}"
    c.run("aws", "s3", "mb", b)
    c.run("aws", "s3", "sync", tree, f"{b}/t")
    c.run("aws", "s3", "sync", f"{b}/t", c.home / "back")
    same(tree, c.home / "back")
    assert c.run("aws", "s3", "sync", tree, f"{b}/t") == "", "a second sync found something to do"
    assert "20971523" in c.run("aws", "s3", "ls", "--recursive", b)
    c.run("aws", "s3", "cp", f"{b}/t/big.bin", f"{b}/copy.bin")
    c.run("aws", "s3", "mv", f"{b}/copy.bin", f"{b}/moved.bin")
    c.run("aws", "s3", "cp", f"{b}/moved.bin", c.home / "moved.bin")
    assert (c.home / "moved.bin").read_bytes() == (tree / "big.bin").read_bytes()
    # By default this client still presigns with version 2 for some endpoints, which s0 refuses on purpose.
    c.run("aws", "configure", "set", "default.s3.signature_version", "s3v4")
    url = c.run("aws", "s3", "presign", f"{b}/t/one").strip()
    assert c.run("curl", "-sf", url) == "1"
    c.run("aws", "s3api", "put-bucket-versioning", "--bucket", c.bucket, "--versioning-configuration", "Status=Enabled")
    c.run("aws", "s3api", "put-object-tagging", "--bucket", c.bucket, "--key", "t/one", "--tagging", "TagSet=[{Key=a,Value=b}]")
    assert json.loads(c.run("aws", "s3api", "get-object-tagging", "--bucket", c.bucket, "--key", "t/one"))["TagSet"] == [{"Key": "a", "Value": "b"}]
    c.run("aws", "s3", "rm", "--recursive", b)
    assert c.run("aws", "s3", "ls", b) == ""
    c.run("aws", "s3", "cp", f"{b}/t/one", "x", ok=False)


def test_mc(c, tree):
    c.need("mc")
    env = {"MC_HOST_s0": c.url.replace("http://", f"http://{c.key['access']}:{c.key['secret']}@"), "MC_CONFIG_DIR": str(c.home / "mc")}
    mc = lambda *a, **k: c.run("mc", "--quiet", *a, **env, **k)
    b = f"s0/{c.bucket}"
    mc("mb", b)
    mc("mirror", tree, f"{b}/t")
    mc("mirror", f"{b}/t", c.home / "back")
    same(tree, c.home / "back")
    assert mc("diff", tree, f"{b}/t") == ""
    assert "big.bin" in mc("ls", "--recursive", b)
    assert mc("cat", f"{b}/t/one") == "1"
    mc("stat", f"{b}/t/big.bin")
    mc("cp", f"{b}/t/big.bin", f"{b}/copy.bin")
    mc("version", "enable", b)
    mc("tag", "set", f"{b}/t/one", "a=b")
    mc("ilm", "rule", "add", "--expire-days", "30", b)
    mc("anonymous", "set", "download", b)
    assert c.run("curl", "-sf", f"{c.url}/{c.bucket}/t/one") == "1"
    mc("anonymous", "set", "none", b)
    c.run("curl", "-sf", f"{c.url}/{c.bucket}/t/one", ok=False)
    mc("rm", "--recursive", "--force", "--versions", b)
    mc("rb", b)


def test_rclone(c, tree):
    c.need("rclone")
    env = {"RCLONE_CONFIG_S0_TYPE": "s3", "RCLONE_CONFIG_S0_PROVIDER": "Minio", "RCLONE_CONFIG_S0_ENDPOINT": c.url, "RCLONE_CONFIG_S0_ACCESS_KEY_ID": c.key["access"],
           "RCLONE_CONFIG_S0_SECRET_ACCESS_KEY": c.key["secret"], "RCLONE_S3_UPLOAD_CUTOFF": "8M", "RCLONE_S3_CHUNK_SIZE": "5M", "RCLONE_RETRIES": "1", "RCLONE_LOW_LEVEL_RETRIES": "1"}
    rclone = lambda *a, **k: c.run("rclone", *a, **env, **k)
    b = f"s0:{c.bucket}"
    rclone("mkdir", b)
    rclone("sync", tree, f"{b}/t")
    rclone("check", "--download", tree, f"{b}/t")
    rclone("sync", f"{b}/t", c.home / "back")
    same(tree, c.home / "back")
    rclone("copy", f"{b}/t", f"{b}/u")
    rclone("check", f"{b}/t", f"{b}/u")
    (tree / "one").unlink()
    rclone("sync", tree, f"{b}/t")
    assert "one" not in rclone("lsf", f"{b}/t").split()
    rclone("purge", b)


def test_restic(c, tree):
    """A backup tool: many small objects, conditions, deletes, and it checks every byte."""
    c.need("restic")
    env = {"RESTIC_REPOSITORY": f"s3:{c.url}/{c.bucket}", "RESTIC_PASSWORD": "test", "RESTIC_CACHE_DIR": str(c.home / "cache")}
    restic = lambda *a, **k: c.run("restic", *a, **env, **k)
    restic("init")
    restic("backup", tree)
    (tree / "one").write_text("changed")
    restic("backup", tree)
    restic("check", "--read-data")
    restic("restore", "latest", "--target", c.home / "back")
    same(tree, c.home / "back" / tree.relative_to("/"))
    restic("forget", "--keep-last", "1", "--prune")
    restic("check", "--read-data")


def test_s3cmd(c, tree):
    c.need("s3cmd")
    host = c.url.split("//")[1]
    s3cmd = lambda *a, **k: c.run("s3cmd", f"--access_key={c.key['access']}", f"--secret_key={c.key['secret']}", f"--host={host}", f"--host-bucket={host}", "--no-ssl", "--no-progress",
                                  "--multipart-chunk-size-mb=5", "--max-retries=1", *a, **k)
    b = f"s3://{c.bucket}"
    s3cmd("mb", b)
    s3cmd("sync", f"{tree}/", f"{b}/t/")
    (c.home / "back").mkdir()
    s3cmd("sync", f"{b}/t/", f"{c.home}/back/")
    same(tree, c.home / "back")
    s3cmd("info", f"{b}/t/one")
    s3cmd("del", "--recursive", "--force", b)
    s3cmd("rb", b)


def test_boto3_transfers(c, tree):
    """Parallel parts and ranges, as training jobs and data tools do them."""
    c.s3.create_bucket(Bucket=c.bucket)
    how = TransferConfig(multipart_threshold=6 * 2**20, multipart_chunksize=5 * 2**20, max_concurrency=8)
    c.s3.upload_file(str(tree / "big.bin"), c.bucket, "big", Config=how)
    c.s3.download_file(c.bucket, "big", str(c.home / "back"), Config=how)
    data = (tree / "big.bin").read_bytes()
    assert (c.home / "back").read_bytes() == data
    assert c.s3.get_object(Bucket=c.bucket, Key="big", Range="bytes=5242870-5242890")["Body"].read() == data[5242870:5242891]
    assert c.s3.get_object(Bucket=c.bucket, Key="big", Range="bytes=-7")["Body"].read() == data[-7:]


def test_early_answers_close_the_connection(c):
    """The aws program misreads the next answer on a connection, and hangs, if a request with "Expect: 100-continue"
    got its final answer without a "100 Continue" and the connection stayed open. An empty object is such a request."""
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "security"))
    import raw
    c.s3.create_bucket(Bucket=c.bucket)
    for name, key in {"empty": c.key, "refused": {**c.key, "secret": "wrong"}}.items():
        h = raw.sign("PUT", c.url, f"/{c.bucket}/{name}", key, {"content-length": "0" if name == "empty" else "5"}, "UNSIGNED-PAYLOAD")
        head = f"PUT /{c.bucket}/{name} HTTP/1.1\r\nexpect: 100-continue\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n"
        at = c.url.split("//")[1].split(":")
        with socket.create_connection((at[0], int(at[1])), 5) as s:
            s.sendall(head.encode())
            first = s.recv(4096).lower()
        assert first.startswith(b"http/1.1 100 ") or b"\r\nconnection: close\r\n" in first, (name, first)


def test_readers_never_see_a_mix(c):
    """Promise 2 through real connections: while writers replace an object, every read is one whole version."""
    c.s3.create_bucket(Bucket=c.bucket)
    size, wrong, reads = 300_000, [], []
    c.s3.put_object(Bucket=c.bucket, Key="k", Body=b"0" * size)
    stop = threading.Event()

    def write(letter):
        while not stop.is_set():
            c.s3.put_object(Bucket=c.bucket, Key="k", Body=letter * size)

    def read():
        for _ in range(100):
            got = c.s3.get_object(Bucket=c.bucket, Key="k")["Body"].read()
            reads.append(1)
            if len(got) != size or len(set(got)) != 1:
                wrong.append(sorted(set(got)))

    writers = [threading.Thread(target=write, args=(x,)) for x in (b"1", b"2")]
    readers = [threading.Thread(target=read) for _ in range(4)]
    for t in writers + readers:
        t.start()
    for t in readers:
        t.join()
    stop.set()
    for t in writers:
        t.join()
    assert wrong == [] and len(reads) == 400


def test_one_winner(c):
    """Promise 4 through real connections: of 8 create-only writes at once, exactly one succeeds."""
    c.s3.create_bucket(Bucket=c.bucket)
    for i in range(30):
        won = []

        def go(n):
            try:
                c.s3.put_object(Bucket=c.bucket, Key=f"k{i}", Body=str(n).encode(), IfNoneMatch="*")
                won.append(n)
            except c.s3.exceptions.ClientError as e:
                assert e.response["ResponseMetadata"]["HTTPStatusCode"] in (409, 412)

        ts = [threading.Thread(target=go, args=(n,)) for n in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert len(won) == 1, (i, won)
        assert c.s3.get_object(Bucket=c.bucket, Key=f"k{i}")["Body"].read() == str(won[0]).encode()
