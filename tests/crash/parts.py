"""Reads big objects from one s0 process with eight disks, while up to three of them hang, refuse reads or return wrong bytes.
Every read has to give exactly what was stored. Needs root, gcc and libfuse3-dev.
  parts.py BINARY [--rounds N] [--seed N]"""
import argparse, concurrent.futures, os, pathlib, random, subprocess, sys, time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from faults import Rig, drop_cache
from power import ROOT, body, sh
from botocore.exceptions import BotoCoreError, ClientError

ILLS = ["hang-reads", "bad-reads", "flip-read 3", "flip-read 100000", "wrong-read 100000 1048576"]
SIZES = [300_000, 3_000_000, 17_000_000, 40_000_001]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("binary")
    p.add_argument("--rounds", type=int, default=20)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--only", default="", help="what disks 3 and 7 do, instead of something at random")
    p.add_argument("--out", default="/dev/shm/s0-parts")
    a = p.parse_args()
    a.machines, a.per, a.fs, a.size = 1, 8, "ext4", 512
    out = pathlib.Path(a.out)
    out.mkdir(exist_ok=True)
    sh("gcc", "-O2", "-o", str(out / "baddisk"), str(pathlib.Path(__file__).parent / "baddisk.c"), *sh("pkg-config", "--cflags", "--libs", "fuse3").split())
    dice = random.Random(a.seed)
    rig = Rig(a, "parts")
    bad = 0
    try:
        c = rig.servers[0].client()
        c.create_bucket(Bucket="box")
        stored = {}
        for i in range(16):
            key, size = f"k{i}", SIZES[i % len(SIZES)]
            stored[key] = body(key, 0, size)
            c.put_object(Bucket="box", Key=key, Body=stored[key])

        def read(key):
            data, begun = stored[key], time.time()
            at = dice.randrange(len(data)) if dice.random() < 0.5 else 0
            end = min(len(data), at + dice.choice([1, 70_000, 5_000_000, len(data)]))
            try:
                got = c.get_object(Bucket="box", Key=key, Range=f"bytes={at}-{end - 1}")["Body"].read()
                why = "" if got == data[at:end] else f"{len(got)} wrong bytes"
            except (BotoCoreError, ClientError) as e:
                why = str(e)
            return (time.time() - begun, f"{key} from {at} to {end}: {why}" if why else "")

        env = {**os.environ, "S0_ACCESS_KEY": ROOT["access"], "S0_SECRET_KEY": ROOT["secret"], "S0_SERVER": rig.servers[0].url}
        status = lambda: subprocess.run([a.binary, "status"], env=env, capture_output=True, text=True).stdout
        for n in range(a.rounds):
            # The first two disks hold the log and its note, without which this one machine stops.
            ill = {d: dice.choice(ILLS) for d in dice.sample(range(2, 8), 1 + n % 2)} if not a.only else dict(zip((3, 7), a.only.split(",")))
            for d, what in ill.items():
                rig.tell(f"{d} {what}")
            drop_cache()
            with concurrent.futures.ThreadPoolExecutor(8) as pool:
                all = list(pool.map(read, [k for k in stored for _ in range(2)]))
            for d in ill:
                rig.tell(f"{d} ok")
            wrong = [x[1] for x in all if x[1]]
            bad += len(wrong)
            print(f"{ill}: {len(all)} reads, slowest {max(x[0] for x in all):.1f} s, {len(wrong)} bad {wrong[:3] if wrong else ''}", flush=True)
            if wrong:
                print(status())
            time.sleep(1)
    finally:
        rig.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
