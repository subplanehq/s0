"""Starts an s0 server for tests, and makes the users that the tests sign in as."""
import json, os, re, secrets, signal, socket, subprocess, time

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


class Server:
    """One `s0 server --memory` on a free port of this machine."""

    def __init__(self, binary, log, options=()):
        self.options = list(options)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.binary = binary
        self.log = log
        self.root = {"name": "root", "id": "root", "access": "s0suite", "secret": secrets.token_urlsafe(30)}
        env = {**os.environ, "MINIO_ROOT_USER": self.root["access"], "MINIO_ROOT_PASSWORD": self.root["secret"]}
        with open(log, "wb") as out:
            self.process = subprocess.Popen(
                [binary, "server", "--listen", f"127.0.0.1:{self.port}", *self.options],
                env=env, stdout=out, stderr=out)
        for _ in range(200):
            if self.process.poll() is not None:
                break
            try:
                # The port opens before the root key is known, so this asks something with it.
                client("s3", self.url, self.root).list_buckets()
                return
            except (BotoCoreError, ClientError):
                time.sleep(0.05)
        self.process.kill()
        raise SystemExit(f"s0 did not start, see {log}")

    def stop(self):
        """Returns what went wrong, or an empty string."""
        early = self.process.poll()
        if early is not None:
            return f"the server ended during the tests, with status {early}"
        self.process.send_signal(signal.SIGTERM)
        try:
            status = self.process.wait(15)
        except subprocess.TimeoutExpired:
            self.process.kill()
            return "the server did not stop within 15 s of SIGTERM"
        text = open(self.log, errors="replace").read()
        if self.root["secret"] in text:
            return "the root secret is in the log"
        if re.search(r"\b(panic|trap(ped)?)\b", text, re.I):
            return "the log reports a panic or a trap"
        return "" if status == 0 else f"the server stopped with status {status}"
