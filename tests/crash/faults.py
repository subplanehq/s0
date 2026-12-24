"""Runs a cluster of three s0 processes with two disks each, or one process with four, breaks one disk under load, and looks
for everything that was confirmed. Needs root, gcc and libfuse3-dev.
  faults.py BINARY [--machines 3|1] [--fs ext4] [--only FAULT,...] [--disk N]
Disk 0 holds the Raft log of the first machine and disk 1 its note."""
import argparse, mmap, os, pathlib, random, shutil, signal, struct, subprocess, sys, threading, time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from power import GONE, ROOT, S0, attach, body, sh, unmount_all
import server
from botocore.exceptions import BotoCoreError, ClientError

FAULTS = {
    "hang": "hang", "hang-writes": "hang-writes", "bad-reads": "bad-reads", "bad-writes": "bad-writes", "bad-flush": "bad-flush",
    "one-bad-flush": "bad-flush 1", "lose": "lose 200", "flip-write": "flip-write 40", "flip-read": "flip-read 40",
    "misplace": "misplace 40 1048576", "wrong-read": "wrong-read 40 1048576", "kill": "", "full": "",
}


class Watch:
    """Writers and readers that go on while a disk fails. A write without an answer may have happened, and still may."""

    def __init__(self, servers, threads=6):
        self.servers = servers
        self.over = threading.Event()
        self.lock = threading.Lock()
        self.may = {}
        self.wrong = []
        self.done = []
        self.failed = []
        self.threads = [threading.Thread(target=self.work, args=(i,), daemon=True) for i in range(threads)]
        for t in self.threads:
            t.start()

    def work(self, me):
        dice = random.Random(me)
        clients = [server.client("s3", s.url, {"access": "crashtest", "secret": "crash-test-only-secret"}) for s in self.servers]
        at, n = me % len(clients), 0
        while not self.over.is_set():
            n += 1
            key = f"t{me}/k{dice.randrange(20)}"
            begun = time.time()
            try:
                if dice.random() < 0.5 and key in self.may:
                    self.read(clients[at], key)
                else:
                    size = dice.choice([0, 100, 4096, 16385, 40000, 115000, 700000, 3000000])
                    gone = dice.random() < 0.15
                    known, maybe = self.may.get(key, (GONE, []))
                    what = GONE if gone else (n, size)
                    self.may[key] = (known, maybe + [what])
                    if gone:
                        clients[at].delete_object(Bucket="box", Key=key)
                    else:
                        clients[at].put_object(Bucket="box", Key=key, Body=body(key, n, size))
                    self.may[key] = (what, maybe)
                self.done.append((begun, time.time(), at))
            except (BotoCoreError, ClientError) as e:
                self.failed.append((begun, time.time(), at, str(e)))
                at = (at + 1) % len(clients)
            time.sleep(0.02)

    def read(self, c, key):
        known, maybe = self.may[key]
        try:
            data = c.get_object(Bucket="box", Key=key)["Body"].read()
        except ClientError as e:
            if e.response["Error"]["Code"] != "NoSuchKey":
                raise
            data = None
        for x in [known, *maybe]:
            if (data is None) == (x == GONE) and (data is None or len(data) == x[1] and data == body(key, *x)):
                return
        self.wrong.append(f"{key} should be {known} or one of {maybe}, but " + ("is gone" if data is None else f"has {len(data)} other bytes"))

    def read_all(self, s0):
        c = s0.client()
        bad = []
        for key in sorted(self.may):
            end = time.time() + 20
            while True:
                try:
                    self.read(c, key)
                    break
                except (BotoCoreError, ClientError) as e:
                    if time.time() > end:
                        bad.append(f"{key} can't be read: {e}")
                        if len(bad) > 2:
                            return bad
                        break
                    time.sleep(0.5)
        return bad

    def pause(self, since):
        """The longest time without a finished request, over all clients."""
        ends = sorted([since, time.time()] + [e for _, e, _ in self.done if e > since])
        return max(b - a for a, b in zip(ends, ends[1:]))


class Rig:
    def __init__(self, a, name):
        self.a = a
        self.folder = pathlib.Path(a.out) / name
        shutil.rmtree(self.folder, ignore_errors=True)
        self.per = getattr(a, "per", 4 if a.machines == 1 else 2)
        self.count = a.machines * self.per
        self.disks = self.folder / "disks"
        self.disks.mkdir(parents=True)
        for d in range(self.count):
            with open(self.disks / f"disk{d}", "wb") as f:
                f.truncate(a.size << 20)
        self.mount = self.folder / "fuse"
        self.mount.mkdir()
        self.fuse = subprocess.Popen([str(pathlib.Path(a.out) / "baddisk"), str(self.mount), str(self.disks), str(self.count), "0"], stdout=subprocess.PIPE)
        self.fuse.stdout.readline()
        self.dirs = [self.folder / f"d{d}" for d in range(self.count)]
        self.loops = []
        for d in range(self.count):
            self.dirs[d].mkdir()
            dev = attach(self.mount / f"disk{d}", "--direct-io=on")
            self.loops.append(dev)
            sh(f"mkfs.{a.fs}", "-q", *(["-K"] if a.fs == "xfs" else ["-E", "nodiscard"]), dev)
            sh("mount", dev, str(self.dirs[d]))
        self.inside = [server.free_port() for _ in range(a.machines)]
        self.servers = [self.start(m) for m in range(a.machines)]
        for s in self.servers:
            if not s.ready(60):
                raise SystemExit(f"no start, see {s.log}")

    def start(self, m):
        options, more = [], {}
        if self.a.machines > 1:
            names = ",".join(f"m{i}=127.0.0.1:{p}" for i, p in enumerate(self.inside))
            options = ["--internal", f"127.0.0.1:{self.inside[m]}", "--name", f"m{m}", "--bootstrap", names]
            more = {"S0_BOOTSTRAP_SECRET": "crash-test-only-shared-secret"}
        return S0(self.a.binary, self.dirs[m * self.per:(m + 1) * self.per], self.folder / f"m{m}.log", options, **more)

    def tell(self, text):
        with open(self.mount / "ctl", "w") as f:
            f.write(text)

    def close(self):
        for s in self.servers:
            s.process.kill()
        for d in range(self.count):
            self.tell(f"{d} ok")
        for s in self.servers:
            s.process.wait(30)
        unmount_all(self.loops, self.dirs)
        for _ in range(100):
            if subprocess.run(["umount", str(self.mount)], capture_output=True).returncode == 0:
                break
            time.sleep(0.1)
        else:
            print(sh("losetup", "-l"), sh("mount"))
        self.fuse.kill()
        self.fuse.wait()
        shutil.rmtree(self.disks)


def drop_cache():
    with open("/proc/sys/vm/drop_caches", "w") as f:
        f.write("3")


def one(a, fault, disk):
    rig = Rig(a, f"{fault}-{disk}")
    said = []
    machine = disk // rig.per
    try:
        rig.servers[0].client().create_bucket(Bucket="box")
        w = Watch(rig.servers)
        time.sleep(a.calm)
        since = time.time()
        if fault == "kill":
            rig.servers[machine].process.kill()
        elif fault == "full":
            filler = open(rig.dirs[disk] / "lost+found" / "filler", "wb")
            try:
                while True:
                    filler.write(bytes(1 << 20))
                    filler.flush()
            except OSError:
                pass
        else:
            rig.tell(f"{disk} {FAULTS[fault]}")
            drop_cache()
        time.sleep(a.ill)
        pause, end = w.pause(since), time.time()
        failed = [x for x in w.failed if x[0] >= since]
        late = [x for x in w.done if x[0] > end - 10]
        others = [s for i, s in enumerate(rig.servers) if i != machine] or rig.servers
        w.over.set()
        for t in w.threads:
            t.join(40)
        # One machine alone has one log, and stops with it.
        may_stop = a.machines == 1 and (disk < 2 or fault == "kill") and not late
        if not may_stop:
            said += w.read_all(others[0])
        lives = rig.servers[machine].process.poll() is None
        if not late and not may_stop:
            said.append("nothing works any more")

        if fault == "full":
            os.unlink(filler.name)
            filler.close()
        else:
            rig.tell(f"{disk} ok")
        s = rig.servers[machine]
        begun = time.time()
        if lives:
            s.process.send_signal(signal.SIGTERM)
            try:
                s.process.wait(20)
            except subprocess.TimeoutExpired:
                said.append("the machine with the bad disk doesn't stop within 20 s of SIGTERM")
                s.process.kill()
                s.process.wait(20)
        if a.fs == "ext4" or a.fs == "xfs":
            dev, d = rig.loops[disk], rig.dirs[disk]
            sh("umount", str(d))
            again = subprocess.run(["mount", dev, str(d)], capture_output=True, text=True)
            if again.returncode:
                sh(f"mkfs.{a.fs}", "-q", "-F" if a.fs == "ext4" else "-f", dev)
                sh("mount", dev, str(d))
                print(f"  {fault} {disk}: the file system was beyond repair, so the disk came back empty")
        rig.servers[machine] = rig.start(machine)
        if a.machines == 1 and not rig.servers[machine].ready(12) and "log.lost" in open(rig.servers[machine].log).read():
            env = {**os.environ, "S0_ACCESS_KEY": ROOT["access"], "S0_SECRET_KEY": ROOT["secret"], "S0_SERVER": rig.servers[machine].url}
            back = subprocess.run([a.binary, "restore", "--yes"], env=env, capture_output=True, text=True)
            if "complete: yes" in back.stdout:
                print(f"  {fault} {disk}: the log was lost, and a restore brought it back")
            else:
                said.append(f"the restore fails: {back.stdout[-200:]} {back.stderr[-200:]}")
        if not rig.servers[machine].ready(40):
            tail = open(rig.servers[machine].log).read().strip().splitlines()[-1:]
            said.append(f"the machine doesn't start again: {tail}")
        for s in rig.servers:
            if s.process.poll() is None:
                said += w.read_all(s)
        said += w.wrong
        print(f"{fault} on disk {disk}: {len(w.done)} requests, {len(failed)} failed, longest pause {pause:.1f} s, "
              f"machine {'waited' if may_stop else 'went on' if lives else 'ended'}: {'BAD ' + str(len(said)) + ' ' + '; '.join(said[:3]) if said else 'nothing lost'}", flush=True)
    finally:
        rig.close()
    return bool(said)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("binary")
    p.add_argument("--machines", type=int, default=3)
    p.add_argument("--fs", default="ext4")
    p.add_argument("--size", type=int, default=1024, help="MB of each disk")
    p.add_argument("--only", default=",".join(FAULTS))
    p.add_argument("--disk", default="0,1")
    p.add_argument("--calm", type=int, default=8)
    p.add_argument("--ill", type=int, default=15)
    p.add_argument("--out", default="/dev/shm/s0-faults")
    a = p.parse_args()
    pathlib.Path(a.out).mkdir(exist_ok=True)
    flags = sh("pkg-config", "--cflags", "--libs", "fuse3").split()
    sh("gcc", "-O2", "-o", f"{a.out}/baddisk", str(pathlib.Path(__file__).parent / "baddisk.c"), *flags)
    bad = 0
    for fault in a.only.split(","):
        for disk in a.disk.split(","):
            bad += one(a, fault, int(disk))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
