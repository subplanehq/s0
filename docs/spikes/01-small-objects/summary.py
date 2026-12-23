# Medians over the rounds in the given result files. python3 summary.py results/*.jsonl. Disposable.
import collections, json, statistics, sys
g = collections.defaultdict(list)
for f in sys.argv[1:]:
    for l in open(f):
        d = json.loads(l); s, r, t = d["label"].split("/"); g[t, s].append(d)
print("test system rounds ops/s(median,min,max) p50_ms p99_ms server_cores client_cores cpu_us/op disk_writes/op disk_reads/op bad")
for (t, s), v in sorted(g.items()):
    m = lambda k: statistics.median(d[k] for d in v)
    o = [int(d["ops_per_s"]) for d in v]
    print(t, s, len(v), f"{int(statistics.median(o))},{min(o)},{max(o)}", m("p50_ms"), m("p99_ms"), m("server_cores"), m("client_cores"), m("server_cpu_us_per_op"), m("disk_writes_per_op"), m("disk_reads_per_op"), sum(d["errors"] + d["not_200"] + d["wrong_data"] for d in v))
