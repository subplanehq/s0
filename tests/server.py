"""Starts an s0 server for tests, and makes the users that the tests sign in as."""
import asyncio, itertools, json, os, re, secrets, signal, socket, subprocess, threading, time

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

REGION = "us-east-1"

# All users of s0 are in one account, and creating a bucket gives its owner nothing by itself.
# With this policy each user rules over its own buckets only, as separate AWS accounts would.
# A bucket has no owner yet while it is made, and making one with object lock needs two more rights.
OWN_BUCKETS = {
    "Version": "2012-10-17",
    "Statement": [
        {"Effect": "Allow", "Action": ["s3:CreateBucket", "s3:ListAllMyBuckets"], "Resource": "*"},
        {"Effect": "Allow", "Action": ["s3:PutBucketObjectLockConfiguration", "s3:PutBucketVersioning"], "Resource": "*",
         "Condition": {"Null": {"s0:BucketOwner": "true"}}},
        {"Effect": "Allow", "Action": "s3:*", "Resource": "*",
         "Condition": {"StringEquals": {"s0:BucketOwner": "${aws:username}"}}},
    ],
}


def client(service, url, key, **config):
    """A boto3 client that never retries, so that no failure is hidden."""
    s3 = {"addressing_style": "path"}
    return boto3.client(
        service, endpoint_url=url, region_name=REGION,
        aws_access_key_id=key["access"], aws_secret_access_key=key["secret"],
        config=Config(signature_version="s3v4" if service == "s3" else None, s3=s3,
                      retries={"total_max_attempts": 1}, connect_timeout=5, read_timeout=30, **config))


def make_user(url, root, name, policy):
    iam = client("iam", url, root)
    made = iam.create_user(UserName=name)["User"]
    iam.put_user_policy(UserName=name, PolicyName="test", PolicyDocument=json.dumps(policy))
    key = iam.create_access_key(UserName=name)["AccessKey"]
    return {"name": name, "id": made["UserId"], "access": key["AccessKeyId"], "secret": key["SecretAccessKey"]}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """One `s0 server` on a free port of this machine."""

    def __init__(self, binary, log, options=()):
        self.start_all(log)
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.launch(binary, self.port, options)
        self.wait_for(self.url, 10)

    def start_all(self, log):
        self.log = log
        self.root = {"name": "root", "id": "root", "access": "s0suite", "secret": secrets.token_urlsafe(30)}
        self.processes = []

    def launch(self, binary, port, options, **more):
        env = {**os.environ, "MINIO_ROOT_USER": self.root["access"], "MINIO_ROOT_PASSWORD": self.root["secret"], **more}
        with open(self.log, "ab") as out:
            self.processes.append(subprocess.Popen(
                [binary, "server", "--listen", f"127.0.0.1:{port}", *options], env=env, stdout=out, stderr=out))

    def wait_for(self, url, seconds):
        end = time.time() + seconds
        while time.time() < end and all(p.poll() is None for p in self.processes):
            try:
                client("s3", url, self.root).list_buckets()
                return
            except (BotoCoreError, ClientError):
                time.sleep(0.05)
        for p in self.processes:
            p.kill()
        raise SystemExit(f"s0 did not start, see {self.log}")

    def stop(self):
        """Returns what went wrong, or an empty string."""
        early = [p.poll() for p in self.processes if p.poll() is not None]
        for p in self.processes:
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
        slow = []
        for p in self.processes:
            try:
                p.wait(15)
            except subprocess.TimeoutExpired:
                p.kill()
                slow.append(p)
        if early:
            return f"the server ended during the tests, with status {early[0]}"
        if slow:
            return "the server did not stop within 15 s of SIGTERM"
        text = open(self.log, errors="replace").read()
        if self.root["secret"] in text:
            return "the root secret is in the log"
        if re.search(r"\b(panic|trap(ped)?)\b", text, re.I):
            return "the log reports a panic or a trap"
        bad = [p.returncode for p in self.processes if p.returncode != 0]
        return f"the server stopped with status {bad[0]}" if bad else ""


class Cluster(Server):
    """Three `s0 server` processes on this machine, behind one port.

    Each new connection goes to the next one, so what one of them wrote is read from another."""

    def __init__(self, binary, log, folder, options=()):
        self.start_all(log)
        inside = [free_port() for _ in range(3)]
        outside = [free_port() for _ in range(3)]
        names = ",".join(f"m{i}=127.0.0.1:{p}" for i, p in enumerate(inside))
        shared = secrets.token_urlsafe(24)
        for i in range(3):
            data = folder / f"m{i}"
            data.mkdir()
            self.launch(binary, outside[i], [
                "--data", str(data), "--internal", f"127.0.0.1:{inside[i]}", "--name", f"m{i}", "--bootstrap", names, *options],
                S0_BOOTSTRAP_SECRET=shared)
        for p in outside:
            self.wait_for(f"http://127.0.0.1:{p}", 60)
        self.port = spread(outside)
        self.url = f"http://127.0.0.1:{self.port}"


def spread(ports):
    """Opens a port that passes each new connection to the next of `ports`, and returns it."""
    turn = itertools.cycle(ports)

    async def pump(source, sink):
        try:
            while data := await source.read(1 << 16):
                sink.write(data)
                await sink.drain()
            sink.write_eof()
        except (OSError, RuntimeError):
            sink.close()

    async def serve(reader, writer):
        try:
            back, forth = await asyncio.open_connection("127.0.0.1", next(turn))
        except OSError:
            writer.close()
            return
        await asyncio.gather(pump(reader, forth), pump(back, writer))
        forth.close()
        writer.close()

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    listener = asyncio.run_coroutine_threadsafe(asyncio.start_server(serve, "127.0.0.1", 0, backlog=1024), loop).result()
    return listener.sockets[0].getsockname()[1]
