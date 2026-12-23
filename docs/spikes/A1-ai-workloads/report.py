"""Summarize results.jsonl: python3 report.py results.jsonl"""
import json
import statistics
import sys
from collections import defaultdict

BY_OPS = {"put-images", "put-records", "read-ranges", "read-images", "read-records"}

runs = defaultdict(list)
for line in open(sys.argv[1]):
    r = json.loads(line)
    runs[r["Phase"], r["System"]].append(r)

med = lambda rs, k: statistics.median(r[k] for r in rs)
print("phase|system|rounds|result|unit|spread %|p50 ms|p99 ms|TTFB p99|server CPU s|MB per CPU s|disk read x|disk write x|flush s|errors|vs null")
for (phase, system), rs in runs.items():
    if phase == "list-records":
        key, unit = "Seconds", "s"
    else:
        key, unit = ("OpsPerS", "op/s") if phase in BY_OPS else ("MBps", "MB/s")
    v = [r[key] for r in rs]
    m = statistics.median(v)
    null = runs.get((phase, "null"))
    moved = [r["MBps"] * r["Seconds"] for r in rs]
    per = lambda k: statistics.median(r[k] / b if b else 0 for r, b in zip(rs, moved))
    cpu = statistics.median(b / r["ServerCPU"] if r["ServerCPU"] else 0 for r, b in zip(rs, moved))
    print("|".join(str(x) for x in [
        phase, system, len(rs), f"{m:.3g}" if m < 10 else f"{m:.0f}", unit,
        f"{100 * (max(v) - min(v)) / m:.0f}" if m else "-",
        f"{med(rs, 'P50'):.1f}", f"{med(rs, 'P99'):.1f}", f"{med(rs, 'TTFB99'):.1f}",
        f"{med(rs, 'ServerCPU'):.1f}", f"{cpu:.0f}",
        f"{per('DiskReadMB'):.2f}", f"{per('DiskWriteMB'):.2f}", f"{med(rs, 'SyncSeconds'):.2f}",
        sum(r["Errors"] for r in rs),
        f"{med(null, key) / m:.1f}" if null and m and system != "null" and unit != "s" else "-",
    ]))
    if med(rs, "BgSeconds"):
        print(f"  background: {med(rs, 'BgMBps'):.0f} MB/s for {med(rs, 'BgSeconds'):.1f} s, {med(rs, 'Ops'):.0f} reads counted, max {med(rs, 'Max'):.0f} ms")
