#!/usr/bin/env python3
"""Prints the results of run.sh as Markdown tables, the targets first.  report.py OUT"""
import collections
import json
import pathlib
import statistics
import sys

out = pathlib.Path(sys.argv[1])
# "s0-before" is an earlier s0. Rename "s0" in its results to that, to see what a change did.
SYSTEMS = ["s0", "s0-before", "rustfs", "seaweedfs", "c"]
NAMES = {"s0": "s0", "s0-before": "s0 before", "rustfs": "RustFS strict", "seaweedfs": "SeaweedFS synced", "c": "C upload server"}
SERVER_CORES = 2


def lines(name):
    path = out / name
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


runs = collections.defaultdict(list)  # (load, system) -> one record for each round
for r in lines("small.jsonl"):
    system, _, load = r["label"].split("/")
    runs[load, system].append(r | {"bad": r["errors"] + r["not_200"] + r["wrong_data"], "client": r["client_cores"]})
for name in ("ai.jsonl", "upload.jsonl"):
    for r in lines(name):
        moved = r["MBps"] * r["Seconds"] + r["BgMBps"] * r["BgSeconds"]
        busy = max(r["Seconds"], r["BgSeconds"])
        runs[r["Phase"], r["System"]].append(r | {
            "bad": r["Errors"], "client": r["ClientCPU"] / busy,
            "mb_per_cpu": moved / max(r["ServerCPU"], 0.01),
            "read_x": r["DiskReadMB"] / moved if moved else 0,
        })
for r in lines("slow.jsonl"):
    runs["slow", r["label"].split("/")[0]].append(r | {"bad": r["uploads_failed"] + r["reads_failed"], "client": 0})
for r in lines("other.jsonl"):
    runs[r["what"], r["system"]].append(r | {"bad": 0, "client": 0})


def middle(load, system, key):
    rs = runs.get((load, system))
    return statistics.median(r[key] for r in rs) if rs else None


def show(v):
    if v is None:
        return "–"
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:.1f}" if abs(v) >= 10 else f"{v:.2f}"


def cell(load, system, key):
    """The median. † marks rounds that differ by over 20%, ‡ a load tool near its own limit, and failures are counted."""
    rs = runs.get((load, system))
    if not rs:
        return "–"
    v = [r[key] for r in rs]
    m = statistics.median(v)
    s = show(m)
    if len(v) > 1 and m and (max(v) - min(v)) / m > 0.2:
        s += " †"
    if statistics.median(r["client"] for r in rs) > 1.6:
        s += " ‡"
    bad = sum(r["bad"] for r in rs)
    return s + (f" ({bad} failed)" if bad else "")


SYSTEMS = [s for s in SYSTEMS if any(key[1] == s for key in runs)]


def table(rows, systems=None):
    systems = systems or [s for s in SYSTEMS if s != "c"]
    print("| Load | " + " | ".join(NAMES[s] for s in systems) + " |\n|---|" + "---|" * len(systems))
    for text, load, key in rows:
        print(f"| {text} | " + " | ".join(cell(load, s, key) for s in systems) + " |")
    print()


def best(system, loads, key="ops_per_s"):
    v = [middle(load, system, key) for load in loads]
    return max(x for x in v if x is not None) if any(x is not None for x in v) else None


def ratio(a, b):
    return a / b if a is not None and b else None


PUTS, GETS = ["put-16", "put-64", "put-256"], ["get-16", "get-64", "get-256"]


def during(s):
    return ratio(middle("steady-reads-during-save", s, "P99"), middle("steady-reads", s, "P99"))


def protected(s):
    return ratio(middle("steady-reads-during-save", s, "BgMBps"), middle("save-checkpoint", s, "MBps"))


def per_core(x):
    return x / SERVER_CORES if x is not None else None


def gb(load):
    return lambda s: ratio(middle(load, s, "mb_per_cpu"), 1000)


# text, the mark, whether more is better, how to compute it for a system
TARGETS = [
    ("4 KB PUT/s per core, synced", 3000, True, lambda s: per_core(best(s, PUTS))),
    ("4 KB GET/s per core", 10000, True, lambda s: per_core(best(s, GETS))),
    ("4 KB PUT p99, 16 connections, ms", 8, False, lambda s: middle("put-16", s, "p99_ms")),
    ("4 KB PUT p99, 64 connections, ms", 8, False, lambda s: middle("put-64", s, "p99_ms")),
    ("4 KB PUT p99, 256 connections, ms", 8, False, lambda s: middle("put-256", s, "p99_ms")),
    ("Uploads of 64 MiB against the C server, 1 at once", 0.7, True, lambda s: ratio(middle("upload-1", s, "MBps"), middle("upload-1", "c", "MBps"))),
    ("Uploads of 64 MiB against the C server, 16 at once", 0.7, True, lambda s: ratio(middle("upload-16", s, "MBps"), middle("upload-16", "c", "MBps"))),
    ("Large reads, GB per CPU-second", 1.5, True, gb("read-shards")),
    ("Large uploads, 8 parts at once, GB per CPU-second", 0.5, True, gb("put-model")),
    ("Read p99 during a checkpoint, times its value alone", 3, False, during),
    ("Checkpoint speed with reads going on, against without", 0.7, True, protected),
    ("Bytes read from disk per byte asked for, 6 to 49 KB ranges", 1.2, False, lambda s: middle("read-ranges", s, "read_x")),
    ("List 20,000 keys, s", 0.5, False, lambda s: middle("list-records", s, "Seconds")),
]

others = [s for s in SYSTEMS if s not in ("s0", "c")]
print("### Against the targets\n\n| Target | Mark | s0 | | " + " | ".join(NAMES[s] for s in others) + " |\n|" + "---|" * (4 + len(others)))
for text, mark, more, of in TARGETS:
    v = of("s0")
    verdict = "not run" if v is None else "pass" if (v >= mark if more else v <= mark) else "**MISS**"
    print(f"| {text} | {'≥' if more else '≤'} {mark:,} | {show(v)} | {verdict} | " + " | ".join(show(of(s)) for s in others) + " |")

print("\n### Small objects, 4 KB\n")
table([(f"PUT/s, {c} connections", f"put-{c}", "ops_per_s") for c in (1, 16, 64, 256)]
      + [(f"PUT p99 ms, {c} connections", f"put-{c}", "p99_ms") for c in (1, 16, 64, 256)]
      + [(f"GET/s, {c} connections", f"get-{c}", "ops_per_s") for c in (16, 64, 256)]
      + [(f"GET p99 ms, {c} connections", f"get-{c}", "p99_ms") for c in (16, 64, 256)]
      + [("Server CPU per PUT, µs, 64 connections", "put-64", "server_cpu_us_per_op"),
         ("Server CPU per GET, µs, 64 connections", "get-64", "server_cpu_us_per_op"),
         ("First read after `kill -9`, ms", "first read after kill -9", "ms"),
         ("Peak memory, MB", "peak memory after small", "mb")])

print("### AI loads\n")
table([("Write 128 MiB shards, MB/s", "put-shards", "MBps"),
       ("Write 115 KB images, per s", "put-images", "OpsPerS"),
       ("Write 4 KB records, per s", "put-records", "OpsPerS"),
       ("List 20,000 keys, s", "list-records", "Seconds"),
       ("Read whole shards, 8 readers, MB/s", "read-shards", "MBps"),
       ("Random 6 to 49 KB ranges, 32 readers, per s", "read-ranges", "OpsPerS"),
       ("Read images in random order, 64 readers, per s", "read-images", "OpsPerS"),
       ("Read 4 KB records, 64 readers, per s", "read-records", "OpsPerS"),
       ("Save checkpoint, 8 writers, MB/s", "save-checkpoint", "MBps"),
       ("Restore checkpoint, MB/s", "restore-checkpoint", "MBps"),
       ("Load 2 GiB model, 8 requests at once, MB/s", "load-model-8", "MBps"),
       ("Load model, 32 requests at once, MB/s", "load-model-32", "MBps"),
       ("4 clients load the same model, MB/s", "load-model-4x8", "MBps"),
       ("505 image reads/s alone, p99 ms", "steady-reads", "P99"),
       ("The same during a checkpoint, p50 ms", "steady-reads-during-save", "P50"),
       ("The same during a checkpoint, p99 ms", "steady-reads-during-save", "P99"),
       ("That checkpoint, MB/s", "steady-reads-during-save", "BgMBps"),
       ("Large reads, MB per CPU-second", "read-shards", "mb_per_cpu"),
       ("Large writes, MB per CPU-second", "put-model", "mb_per_cpu"),
       ("Small ranges, bytes from disk per byte asked for", "read-ranges", "read_x"),
       ("Peak memory, MB", "peak memory after ai", "mb")])

print("### Uploads\n")
table([("64 MiB objects, 1 at once, MB/s", "upload-1", "MBps"),
       ("64 MiB objects, 16 at once, MB/s", "upload-16", "MBps"),
       ("One 5 GiB object, MB/s", "upload-5g", "MBps"),
       ("Read it back, MB/s", "read-5g", "MBps"),
       ("Peak memory, MB", "peak memory after upload", "mb")], SYSTEMS)
table([("Small read p99 alone, ms", "slow", "alone_p99_ms"),
       ("Small read p99 with 2,000 slow uploads, ms", "slow", "p99_ms"),
       ("Peak memory with 2,000 slow uploads, MB", "slow", "rss_peak_mb")])
