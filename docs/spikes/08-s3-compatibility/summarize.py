"""Merge the run logs into results.tsv and print the score table.
usage: summarize.py LOG_DIR
pass  = passed the first full run          pass2 = passed only when repeated or with keys/TLS set up
fail  = failed every time it ran           n/t   = not tested on this server (setup missing, or skipped by the suite)"""
import collections, csv, json, pathlib, re, sys
here = pathlib.Path(__file__).parent
logs = pathlib.Path(sys.argv[1])
runs = {"rgw": ["rgw.1", "rgwfresh", "rgwlast", "rgwsolo", "rgwhdr"], "minio": ["minio.1", "minio.2", "miniok.1", "miniok.2", "miniohdr"],
        "rustfs": ["rustfs.1", "rustfs.2", "rustfsk.1", "rustfsk.2", "rustfshdr", "rustfsempty"],
        "seaweedfs": ["weed.1", "weed.2", "weedfresh", "weedk.1", "weedk.2", "weedhdr"], "garage": ["garage.1", "garage.2", "garagehdr"]}
why = {}
def load(p):
    r = {}
    if not p.exists(): return r
    for l in open(p):
        d = json.loads(l)
        if d.get("$report_type") != "TestReport": continue
        t = d["nodeid"].split("/")[-1]
        if d["when"] == "call": r[t] = d["outcome"]
        elif d["when"] == "setup" and d["outcome"] != "passed": r[t] = "skipped" if d["outcome"] == "skipped" else "error"
        if d["outcome"] == "failed" and d["when"] == "call":
            lr = d["longrepr"]; m = lr if isinstance(lr, str) else (lr.get("reprcrash") or {}).get("message", "")
            r["!" + t] = m.split("\n")[0]
    return r
res = {}
for s, fs in runs.items():
    ls = [load(logs / f"{f}.jsonl") for f in fs]
    for t in {k for l in ls for k in l if k[0] != "!"}:
        o = [l[t] for l in ls if t in l]
        v = "pass" if ls[0].get(t) == "passed" else "pass2" if "passed" in o else "fail" if "failed" in o else "n/t"
        if v == "fail": why[s, t] = next(l["!" + t] for l in reversed(ls) if "!" + t in l)
        res[s, t] = v
for t in {t for _, t in res}:   # Ceph keeps SSE-S3 keys only in Vault, which wasn't set up
    if re.search(r"sse[-_]s3", t) and res.get(("rgw", t)) == "fail": res["rgw", t] = "n/t"
rows = list(csv.DictReader(open(here / "classes.tsv"), delimiter="\t"))
review = list(csv.DictReader(open(here / "hand-review.tsv"), delimiter="\t"))
for r in rows:
    r["note"] = ""
    for h in review:
        if r["scope"] == "required" and re.search(h["pattern"], r["test"].split("[")[0]):
            r["scope"] = {"drop": "dropped", "later": "later"}.get(h["verdict"], "required"); r["note"] = "check on AWS" if h["verdict"] == "aws" else ""
with open(here / "required-tests.txt", "w") as f:
    print("# Ceph S3 tests s0 must pass. Made by summarize.py from classes.tsv and hand-review.tsv", file=f)
    for r in sorted((r for r in rows if r["scope"] == "required"), key=lambda r: (r["area"], r["test"])): print(r["test"], "# " + r["area"] + (", " + r["note"] if r["note"] else ""), file=f)
with open(here / "results.tsv", "w") as f:
    print("scope", "area", "test", *runs, "note", sep="\t", file=f)
    for r in rows: print(r["scope"], r["area"], r["test"], *(res.get((s, r["test"]), "n/t") for s in runs), r["note"], sep="\t", file=f)
json.dump({f"{s} {t}": w for (s, t), w in why.items()}, open(logs / "why.json", "w"), indent=0)
n = collections.defaultdict(collections.Counter)
for r in rows:
    if r["scope"] in ("later", "dropped"): continue
    for s in runs:
        for k in ((r["scope"], "ALL"), (r["scope"], r["area"])): n[k][s, res.get((s, r["test"]), "n/t")] += 1
for k in sorted(n, key=lambda k: (k[0] != "required", k[0], k[1] != "ALL", k[1])):
    c = n[k]; cell = lambda s: f'{c[s,"pass"]+c[s,"pass2"]}/{sum(c[s,x] for x in ("pass","pass2","fail"))}' + (f' ({c[s,"n/t"]} n/t)' if c[s,"n/t"] else "")
    print(f"{k[0]:9}{k[1]:46}", *(f"{cell(s):18}" for s in runs))
