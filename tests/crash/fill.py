"""Fills a disk of s0 with objects until it refuses more, and looks whether reads, deletes and restarts still work.
  fill.py BINARY [--size MB] [--object BYTES]   needs root"""
import argparse, os, pathlib, shutil, signal, subprocess, sys, threading, time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from power import S0, attach, body, sh, unmount_all
from botocore.exceptions import BotoCoreError, ClientError


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("binary")
    p.add_argument("--size", type=int, default=1024)
    p.add_argument("--object", type=int, default=16000)
    p.add_argument("--starts", type=int, default=3)
    p.add_argument("--out", default="/dev/shm/s0-fill")
    a = p.parse_args()
    folder = pathlib.Path(a.out)
    shutil.rmtree(folder, ignore_errors=True)
    data = folder / "d"
    data.mkdir(parents=True)
    with open(folder / "disk", "wb") as f:
        f.truncate(a.size << 20)
    dev = attach(folder / "disk")
    sh("mkfs.ext4", "-q", dev)
    sh("mount", dev, str(data))
    s0 = S0(a.binary, [data], folder / "log")
    said = []
    try:
        s0.ready()
        s0.client().create_bucket(Bucket="box")
        stored, over, why = {}, threading.Event(), []

        def work(me):
            c, n, bad = s0.client(), 0, 0
            while not over.is_set():
                n += 1
                key = f"{me}/{n}"
                try:
                    c.put_object(Bucket="box", Key=key, Body=body(key, 0, a.object))
                    stored[key] = 0
                    bad = 0
                except (BotoCoreError, ClientError) as e:
                    bad += 1
                    why.append(str(e))
                    if bad > 1:
                        return

        threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
        begun = time.time()
        for t in threads:
            t.start()
        for t in threads:
            t.join(300)
        over.set()
        print(f"{time.time() - begun:.0f} s: {len(stored)} objects stored, then: {sorted(set(why))}")
        print(sh("df", "-m", str(data)).splitlines()[-1])
        print(sh("du", "-m", "-d1", str(data)))

        def check(when):
            c = s0.client()
            lost = 0
            keys = sorted(stored)
            for key in keys[:: max(1, len(keys) // 300)]:
                try:
                    if c.get_object(Bucket="box", Key=key)["Body"].read() != body(key, 0, a.object):
                        said.append(f"{when}: {key} has other bytes")
                except (BotoCoreError, ClientError) as e:
                    lost += 1
                    last = e
                    if lost > 1:
                        break
            if lost:
                said.append(f"{when}: objects can't be read: {last}")
            try:
                key = keys[-1]
                c.delete_object(Bucket="box", Key=key)
                stored.pop(key)
            except (BotoCoreError, ClientError) as e:
                said.append(f"{when}: a delete fails: {e}")

        check("full")
        for i in range(a.starts):
            s0.stop(signal.SIGKILL if i % 2 else signal.SIGTERM)
            s0 = S0(a.binary, [data], folder / "log")
            if not s0.ready():
                said.append(f"start {i + 1} on a full disk fails")
                break
            check(f"after start {i + 1}")
    finally:
        s0.process.kill()
        s0.process.wait()
        unmount_all([dev], [data])
    print(open(folder / "log").read()[-600:])
    print("\n".join(said) or "reads, deletes and a restart work on a full disk")
    return 1 if said else 0


if __name__ == "__main__":
    sys.exit(main())
