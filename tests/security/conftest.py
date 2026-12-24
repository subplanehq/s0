import json, os, uuid

import pytest

import server


class World:
    """The server, its root user, and helpers that make buckets and users for one test."""

    def __init__(self, d):
        self.url, self.root, self.log = d["url"], d["root"], d["log"]
        self.s3 = server.client("s3", self.url, self.root)
        self.iam = server.client("iam", self.url, self.root)

    def bucket(self, *keys, **args):
        name = f"sec-{uuid.uuid4().hex[:16]}"
        self.s3.create_bucket(Bucket=name, **args)
        for k in keys:
            self.s3.put_object(Bucket=name, Key=k, Body=b"SECRET " + k.encode())
        return name

    def user(self, *statements):
        """statements: (actions, resources) or (actions, resources, condition)"""
        rules = [{"Effect": "Allow", "Action": s[0], "Resource": s[1], **({"Condition": s[2]} if len(s) > 2 else {})} for s in statements]
        rules = rules or [{"Effect": "Deny", "Action": "s3:DeleteBucket", "Resource": "arn:aws:s3:::nothing"}]
        return server.make_user(self.url, self.root, f"u-{uuid.uuid4().hex[:12]}", {"Version": "2012-10-17", "Statement": rules})

    def client(self, key, service="s3"):
        return server.client(service, self.url, key)

    def read(self, bucket, key):
        return self.s3.get_object(Bucket=bucket, Key=key)["Body"].read()


@pytest.fixture(scope="session")
def w():
    return World(json.load(open(os.environ["S0_SERVER"])))
