import json, os, pathlib, shutil, subprocess, sys, uuid

import pytest

import server


class Client:
    """Runs command line programs as a user who may do everything with one bucket."""

    def __init__(self, d, home):
        self.url, self.home = d["url"], home
        self.key, self.places = d["root"], [d["tools"], str(pathlib.Path(sys.executable).parent), *os.environ["PATH"].split(":")]
        self.s3 = server.client("s3", self.url, self.key)
        self.bucket = f"cli-{uuid.uuid4().hex[:12]}"
        self.env = {
            "HOME": str(home), "PATH": ":".join(self.places), "TMPDIR": str(home), "LANG": "C.UTF-8",
            "AWS_ACCESS_KEY_ID": self.key["access"], "AWS_SECRET_ACCESS_KEY": self.key["secret"], "AWS_DEFAULT_REGION": server.REGION,
            "AWS_ENDPOINT_URL": self.url, "AWS_EC2_METADATA_DISABLED": "true", "AWS_MAX_ATTEMPTS": "1",
        }

    def need(self, program):
        if not shutil.which(program, path=self.env["PATH"]):
            pytest.skip(f"{program} is not installed")

    def run(self, *args, ok=True, **env):
        p = subprocess.run([str(a) for a in args], env=self.env | env, cwd=self.home, capture_output=True, text=True, timeout=100)
        assert (p.returncode == 0) == ok, f"{' '.join(map(str, args[:4]))}: status {p.returncode}\n{p.stdout[-1500:]}\n{p.stderr[-1500:]}"
        return p.stdout


@pytest.fixture
def c(tmp_path):
    return Client(json.load(open(os.environ["S0_SERVER"])), tmp_path)


@pytest.fixture
def tree(tmp_path):
    """Files of awkward sizes and names, one of them big enough for a multipart upload."""
    d = tmp_path / "tree"
    files = {"empty": b"", "one": b"1", "dir/a b+c&d=e.txt": b"odd name", "dir/é ü.txt": "ünï".encode(), "dir/deep/er/x": os.urandom(70_000), "big.bin": os.urandom(20 * 2**20 + 3)}
    for name, data in files.items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(data)
        os.utime(d / name, (1.7e9, 1.7e9))  # sync tools compare times, and these files are brand new
    return d


def same(a, b):
    names = lambda d: {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*") if p.is_file()}
    x, y = names(a), names(b)
    assert x.keys() == y.keys()
    assert [n for n in x if x[n] != y[n]] == []
