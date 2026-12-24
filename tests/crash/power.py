"""Records every block that a running s0 writes, then starts s0 on the disks as a power cut after each of them could have
left them, and looks for everything it had confirmed. Needs root, gcc and libfuse3-dev.
  power.py BINARY [--fs ext4|xfs] [--disks 2] [--seconds 75] [--points 200] [--jobs 3] [--seed 1]
  --deaf N   the disks ignored the last N flushes. s0 must lose something then, or this test sees nothing."""
import argparse, bisect, hashlib, json, mmap, os, pathlib, random, shutil, signal, struct, subprocess, sys, threading, time
from multiprocessing import Process, Queue

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import server
from botocore.exceptions import BotoCoreError, ClientError

HEAD = struct.Struct("<IIQQ")
WRITE, FLUSH = 1, 2
GONE = "gone"
ROOT = {"access": "crashtest", "secret": "crash-test-only-secret"}


def sh(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout.strip()


def private_mounts():
    os.unshare(os.CLONE_NEWNS)
    sh("mount", "--make-rprivate", "/")


class S0:
    def __init__(self, binary, dirs, log, options=(), **more):
        self.port = server.free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.log = log
        env = {**os.environ, "MINIO_ROOT_USER": ROOT["access"], "MINIO_ROOT_PASSWORD": ROOT["secret"], **more}
        data = [x for d in dirs for x in ("--data", str(d))]
        with open(log, "ab") as out:
            self.process = subprocess.Popen([binary, "server", "--listen", f"127.0.0.1:{self.port}", "--gateways", "2", *data, *options],
                                            env=env, stdout=out, stderr=out)

    def client(self):
        return server.client("s3", self.url, ROOT, max_pool_connections=8)

    def ready(self, seconds=30):
        end = time.time() + seconds
        while time.time() < end and self.process.poll() is None:
            try:
                self.client().list_buckets()
                return True
            except (BotoCoreError, ClientError):
                time.sleep(0.02)
        return False

    def stop(self, sig=signal.SIGTERM):
        if self.process.poll() is None:
            self.process.send_signal(sig)
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def body(key, n, size):
    seed = hashlib.sha256(f"{key}/{n}".encode()).digest()
    return random.Random(seed).randbytes(size)


class Load:
    """Every key has one writer, which waits for each answer, so what a key may hold after a cut is easy to tell."""

    def __init__(self, s0, seq, seed, threads=6, pause=0.03):
        self.s0, self.seq, self.pause = s0, seq, pause
        self.ops = []
        self.lock = threading.Lock()
        self.over = threading.Event()
        self.errors = []
        self.threads = [threading.Thread(target=self.work, args=(i, random.Random(seed * 100 + i))) for i in range(threads)]

    def work(self, me, dice):
        c = self.s0.client()
        n = 0
        while not self.over.is_set():
            n += 1
            key = f"t{me}/k{dice.randrange(12)}"
            kind = dice.choices(["put", "delete", "parts"], [20, 4, 1 if me < 2 else 0])[0]
            size = dice.choice([0, 100, 4096, 9000, 16384, 16385, 40000, 115000, 700000]) if kind == "put" else 5 * 1024 * 1024 + dice.randrange(200000)
            op = {"key": key, "n": n, "size": size, "kind": kind, "from": self.seq(), "to": None}
            with self.lock:
                self.ops.append(op)
            try:
                if kind == "put":
                    c.put_object(Bucket="box", Key=key, Body=body(key, n, size))
                elif kind == "delete":
                    c.delete_object(Bucket="box", Key=key)
                else:
                    up = c.create_multipart_upload(Bucket="box", Key=key)["UploadId"]
                    data = body(key, n, size)
                    parts = [{"PartNumber": i + 1, "ETag": c.upload_part(Bucket="box", Key=key, UploadId=up, PartNumber=i + 1, Body=p)["ETag"]}
                             for i, p in enumerate([data[:5 * 1024 * 1024], data[5 * 1024 * 1024:] or b"x"])]
                    c.complete_multipart_upload(Bucket="box", Key=key, UploadId=up, MultipartUpload={"Parts": parts})
                op["to"] = self.seq()
            except (BotoCoreError, ClientError) as e:
                self.errors.append(f"{kind} {key}: {e}")
            time.sleep(self.pause * dice.random() * 2)

    def run(self, seconds):
        for t in self.threads:
            t.start()
        time.sleep(seconds)
        self.over.set()
        for t in self.threads:
            t.join()


def wanted(ops, at):
    """For each key, what it may hold after a cut at `at`."""
    out = {}
    for op in ops:
        may = out.setdefault(op["key"], [GONE])
        what = GONE if op["kind"] == "delete" else (op["n"], op["size"])
        if op["to"] is not None and op["to"] <= at:
            out[op["key"]] = [what]
        elif op["from"] <= at:
            may.append(what)
    return out


def look(c, want):
    """What is wrong with the answers of a server that was started again."""
    listed = set()
    for page in c.get_paginator("list_objects_v2").paginate(Bucket="box"):
        listed |= {x["Key"] for x in page.get("Contents", [])}
    for key, may in want.items():
        try:
            data = c.get_object(Bucket="box", Key=key)["Body"].read()
        except ClientError as e:
            if e.response["Error"]["Code"] != "NoSuchKey":
                return f"{key}: {e}"
            data = None
        if (data is not None) != (key in listed):
            return f"{key}: the list and the object disagree"
        fits = (GONE in may) if data is None else any(x != GONE and x[1] == len(data) and body(key, *x) == data for x in may)
        if not fits:
            return f"{key} should be {may}, but " + ("is gone" if data is None else f"has {len(data)} other bytes")
    extra = listed - set(want)
    return f"keys that nobody wrote: {sorted(extra)[:3]}" if extra else ""


class Tape:
    def __init__(self, folder, deaf=0):
        self.flushes, self.deaf = {}, deaf
        self.file = open(folder / "log", "rb")
        self.map = mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ)
        self.records = []
        at = 0
        while at + HEAD.size <= len(self.map):
            kind, disk, off, size = HEAD.unpack_from(self.map, at)
            at += HEAD.size
            self.records.append((kind, disk, off, size, at))
            at += size if kind == WRITE else 0

    def last_flush(self, disk, at):
        flushes = self.flushes.setdefault(disk, [i for i, r in enumerate(self.records) if r[0] == FLUSH and r[1] == disk])
        k = bisect.bisect_left(flushes, at)
        k -= self.deaf
        return flushes[k - 1] if k > 0 else 0


class Images:
    """The disks as they were at a moment that only moves forward, and copies of them with a cut."""

    def __init__(self, tape, folder, disks, size):
        self.tape, self.folder, self.disks = tape, folder, disks
        folder.mkdir(parents=True)
        self.base = []
        self.at = [0] * disks
        for d in range(disks):
            f = open(folder / f"base{d}", "w+b")
            f.truncate(size)
            self.base.append(f)

    def put(self, f, r, pick=None):
        _, _, off, size, at = r
        if pick is None:
            os.pwrite(f.fileno(), self.tape.map[at:at + size], off)
            return
        for s in range(0, size, 512):
            if pick():
                os.pwrite(f.fileno(), self.tape.map[at + s:at + min(s + 512, size)], off + s)

    def cut(self, at, how, dice):
        out = []
        for d in range(self.disks):
            safe = self.tape.last_flush(d, at)
            for i in range(self.at[d], safe):
                if self.tape.records[i][0] == WRITE and self.tape.records[i][1] == d:
                    self.put(self.base[d], self.tape.records[i])
            self.at[d] = max(self.at[d], safe)
            path = self.folder / f"cut{d}"
            sh("cp", "--sparse=always", str(self.folder / f"base{d}"), str(path))
            with open(path, "r+b") as f:
                for i in range(safe, at):
                    r = self.tape.records[i]
                    if r[0] != WRITE or r[1] != d or how == "none":
                        continue
                    if how == "all":
                        self.put(f, r)
                    elif how == "writes":
                        if dice.random() < 0.5:
                            self.put(f, r)
                    else:
                        self.put(f, r, lambda: dice.random() < 0.5)
            out.append(path)
        return out


def attach(path, *options):
    for i in range(20):
        try:
            return sh("losetup", "-f", "--show", *options, str(path))
        except subprocess.CalledProcessError:
            if i == 19:
                raise
            time.sleep(0.05)


def mount_all(paths, dirs):
    loops = []
    for p, d in zip(paths, dirs):
        dev = attach(p)
        loops.append(dev)
        # Copies of one XFS share its UUID, and several are open at a time.
        xfs = subprocess.run(["blkid", "-o", "value", "-s", "TYPE", dev], capture_output=True, text=True).stdout.strip() == "xfs"
        sh("mount", *(["-o", "nouuid"] if xfs else []), dev, str(d))
    return loops


def unmount_all(loops, dirs):
    for d in dirs:
        subprocess.run(["umount", str(d)], capture_output=True)
    for x in loops:
        subprocess.run(["losetup", "-d", x], capture_output=True)


def checker(me, a, folder, dirs, ops, points, out):
    private_mounts()
    tape = Tape(folder / "disks", a.deaf)
    images = Images(tape, folder / f"work{me}", a.disks, a.size << 20)
    for at, how, seed in points:
        dice = random.Random(seed)
        log = folder / f"cut-{at}-{how}.log"
        why = ""
        loops = []
        s0 = None
        try:
            loops = mount_all(images.cut(at, how, dice), dirs)
            want = wanted(ops, at)
            for turn in range(2):
                s0 = S0(a.binary, dirs, log)
                if not s0.ready():
                    why = f"start {turn + 1} fails"
                    break
                c = s0.client()
                why = look(c, want)
                if why:
                    why = f"after start {turn + 1}: {why}"
                    break
                for i in range(4):
                    key = f"after/{turn}{i}"
                    c.put_object(Bucket="box", Key=key, Body=body(key, i, 30000 * i))
                    want[key] = [(i, 30000 * i)]
                s0.stop(signal.SIGKILL if dice.random() < 0.5 else signal.SIGTERM)
        except Exception as e:
            why = why or f"{type(e).__name__}: {e} {getattr(e, 'stderr', '')}"
        finally:
            if s0:
                s0.stop(signal.SIGKILL)
            unmount_all(loops, dirs)
        if not why:
            log.unlink(missing_ok=True)
        out.put((at, how, seed, why))
    shutil.rmtree(folder / f"work{me}")
    out.put(None)


def record(a, folder, dirs):
    disks = folder / "disks"
    disks.mkdir()
    for d in range(a.disks):
        with open(disks / f"disk{d}", "wb") as f:
            f.truncate(a.size << 20)
    mount = folder / "fuse"
    mount.mkdir()
    fuse = subprocess.Popen([str(folder / "baddisk"), str(mount), str(disks), str(a.disks), "1"], stdout=subprocess.PIPE)
    fuse.stdout.readline()
    counter = mmap.mmap(os.open(disks / "seq", os.O_RDONLY), 8, prot=mmap.PROT_READ)
    seq = lambda: struct.unpack("<Q", counter[:8])[0]
    loops, s0 = [], None
    try:
        for d in range(a.disks):
            dev = attach(mount / f"disk{d}", "--direct-io=on")
            loops.append(dev)
            sh(f"mkfs.{a.fs}", "-q", *(["-K"] if a.fs == "xfs" else ["-E", "nodiscard"]), dev)
            sh("mount", dev, str(dirs[d]))
        made = seq()
        s0 = S0(a.binary, dirs, folder / "record.log")
        if not s0.ready():
            raise SystemExit(f"s0 does not start, see {folder / 'record.log'}")
        s0.client().create_bucket(Bucket="box")
        begun = seq()
        load = Load(s0, seq, a.seed, pause=a.pause)
        load.run(a.seconds)
        end = seq()
        if load.errors:
            raise SystemExit(f"errors without any fault: {load.errors[:3]}")
        s0.stop()
    finally:
        if s0:
            s0.stop(signal.SIGKILL)
        unmount_all(loops, dirs)
        # The kernel lets go of a loop device a little later.
        for _ in range(100):
            if subprocess.run(["umount", str(mount)], capture_output=True).returncode == 0:
                break
            time.sleep(0.1)
        fuse.wait(20)
    return load.ops, made, begun, end


def pick_points(a, tape, begun, end):
    """Cuts just before and after a flush, where a missing one shows, and anywhere else."""
    dice = random.Random(a.seed)
    flushes = [i for i, r in enumerate(tape.records) if r[0] == FLUSH and begun <= i < end]
    out = []
    for i in range(a.points):
        at = dice.choice(flushes) + dice.choice([0, 1]) if i % 3 else dice.randrange(begun, end)
        out.append((at, dice.choice(["none", "all", "writes", "sectors", "sectors"]), dice.randrange(1 << 30)))
    return sorted(out)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("binary")
    p.add_argument("--fs", default="ext4")
    p.add_argument("--disks", type=int, default=2)
    p.add_argument("--size", type=int, default=1024, help="MB of each disk")
    p.add_argument("--seconds", type=int, default=75)
    p.add_argument("--pause", type=float, default=0.25, help="seconds between two requests of a client")
    p.add_argument("--points", type=int, default=200)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--deaf", type=int, default=0)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out", default="/dev/shm/s0-power")
    a = p.parse_args()
    folder = pathlib.Path(a.out)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    here = pathlib.Path(__file__).parent
    flags = sh("pkg-config", "--cflags", "--libs", "fuse3").split()
    sh("gcc", "-O2", "-o", str(folder / "baddisk"), str(here / "baddisk.c"), *flags)
    dirs = [folder / f"d{i}" for i in range(a.disks)]
    for d in dirs:
        d.mkdir()
    ops, made, begun, end = record(a, folder, dirs)
    json.dump(ops, open(folder / "ops.json", "w"))
    tape = Tape(folder / "disks")
    print(f"{len(ops)} changes, {end - begun} writes and flushes, {len(tape.map) >> 20} MB")
    points = pick_points(a, tape, begun, end)
    out = Queue()
    jobs = [Process(target=checker, args=(i, a, folder, dirs, ops, points[i::a.jobs], out)) for i in range(a.jobs)]
    for j in jobs:
        j.start()
    bad = done = 0
    left = len(jobs)
    while left:
        x = out.get()
        if x is None:
            left -= 1
            continue
        done += 1
        if x[3]:
            bad += 1
            print(f"cut {x[0]} {x[1]} {x[2]}: {x[3]}", flush=True)
    print(f"{done} cuts on {a.fs}, {bad} bad")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
