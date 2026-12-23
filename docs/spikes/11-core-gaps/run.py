#!/usr/bin/env python3
"""Runs the models with TLC. Copied from spike 3. The plan in plan.py says what each run must do.

  python3 run.py --jar tla2tools.jar            every run
  python3 run.py --jar tla2tools.jar Commit     only one model
  python3 run.py --jar tla2tools.jar --bugs     only the planted bugs (--holds, --reach likewise)
Results go to results.json, and counterexamples to traces/."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from plan import RUNS

HERE = Path(__file__).resolve().parent


def run(r, jar, workers, heap, limit=None):
    work = Path(tempfile.mkdtemp(prefix="tlc-"))
    for f in HERE.glob("*.tla"):
        shutil.copy(f, work)
    consts = dict(r["consts"])
    defs = [f"def_{k} == {v}" for k, v in consts.items()]
    (work / "MC.tla").write_text(f"---- MODULE MC ----\nEXTENDS {r['model']}, TLC\n" + "\n".join(defs) + "\n====\n")
    cfg = [f"SPECIFICATION {r.get('spec', 'Spec')}", "CHECK_DEADLOCK FALSE", "CONSTANTS"]
    cfg += [f"  {k} <- def_{k}" for k in consts]
    cfg += [f"INVARIANT {i}" for i in r.get("inv", [])] + [f"PROPERTY {p}" for p in r.get("prop", [])]
    cfg += [f"{k} {v}" for k, v in r.get("extra", {}).items()]
    (work / "MC.cfg").write_text("\n".join(cfg) + "\n")
    cmd = ["java", f"-Xmx{heap}", "-XX:+UseParallelGC", f"-Djava.io.tmpdir={work}", "-cp", str(jar), "tlc2.TLC", "-workers", str(workers),
           "-metadir", str(work / "meta"), "-config", "MC.cfg", "MC"]
    env = {k: v for k, v in os.environ.items() if k not in ("JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS")}
    t0 = time.time()
    log, late = work / "out.txt", ""
    with log.open("w") as f:
        try:
            subprocess.run(cmd, cwd=work, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=limit or r.get("timeout", 3600))
        except subprocess.TimeoutExpired:
            late = "\nTIMED OUT"
    out = log.read_text() + late
    secs = round(time.time() - t0, 1)
    m = re.search(r"Invariant (\w+) is violated", out)
    broken = m.group(1) if m else "liveness" if "Temporal properties were violated" in out else None
    done = "Model checking completed. No error has been found." in out
    got = broken or ("holds" if done else "cut off" if "TIMED OUT" in out else "ERROR")
    n = re.findall(r"([\d,]+) states generated.*?([\d,]+) distinct states found", out)
    n = n or re.findall(r"([\d,]+) states generated.*?([\d,]+) distinct states found", out) or re.findall(
        r"Progress\(\d+\) at .*?: ([\d,]+) states generated.*?, ([\d,]+) distinct", out)
    left = re.findall(r"([\d,]+) states left on queue", out)
    d = re.findall(r"depth of the complete state graph search is (\d+)", out)
    steps = [s for s in re.findall(r"^State \d+: <(.+?) line", out, re.M)]
    want = r["want"]
    ok = got == want or (isinstance(want, list) and got in want)
    if broken or got == "ERROR":
        (HERE / "traces").mkdir(exist_ok=True)
        (HERE / "traces" / f"{r['model']}-{r['name']}.txt").write_text(out[out.find("Error:"):] if "Error:" in out else out)
    shutil.rmtree(work, ignore_errors=True)
    return dict(model=r["model"], kind=r["kind"], name=r["name"], what=r["what"], want=want, got=got, ok=ok,
                steps=len(steps), trace=steps, distinct=int(n[-1][1].replace(",", "")) if n else 0,
                generated=int(n[-1][0].replace(",", "")) if n else 0, depth=int(d[-1]) if d else None,
                queue=int(left[-1].replace(",", "")) if left else None, seconds=secs,
                consts=consts)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("model", nargs="*")
    p.add_argument("--jar", required=True)
    p.add_argument("--name")
    p.add_argument("--limit", type=int, help="stop each run after this many seconds")
    for k in ("bugs", "holds", "reach"):
        p.add_argument(f"--{k}", action="store_true")
    a = p.parse_args()
    kinds = [k for k, on in (("bug", a.bugs), ("holds", a.holds), ("harmless", a.holds), ("reach", a.reach)) if on] or ["bug", "holds", "harmless", "reach"]
    todo = [r for r in RUNS if r["kind"] in kinds and (not a.model or r["model"] in a.model) and (not a.name or re.search(a.name, r["name"]))]
    jar, res = Path(a.jar).resolve(), []

    def show(x):
        res.append(x)
        print(f"{'ok  ' if x['ok'] else 'FAIL'} {x['kind']:8} {x['model']:9} {x['name']:34} {x['got']:20} "
              f"{x['steps'] or x['depth']!s:>4} steps {x['distinct']:>12,} states {x['seconds']:>7}s" + (f" ({x['queue']:,} queued)" if x["queue"] else ""), flush=True)

    small = [r for r in todo if r["kind"] in ("bug", "reach")]          # short runs, four at a time on one core each
    with ThreadPoolExecutor(4) as ex:
        for x in ex.map(lambda r: run(r, jar, 1, "3g", a.limit), small):
            show(x)
    for r in [r for r in todo if r["kind"] in ("holds", "harmless")]:        # long runs, one at a time on every core
        show(run(r, jar, os.cpu_count(), "11g", a.limit))
    f = HERE / "results.json"
    old = {(x["model"], x["name"]): x for x in json.loads(f.read_text())} if f.exists() else {}
    old.update({(x["model"], x["name"]): x for x in res})
    keep = {(r["model"], r["name"]) for r in RUNS}
    f.write_text(json.dumps([v for k, v in sorted(old.items()) if k in keep], indent=1) + "\n")
    print(f"{sum(x['ok'] for x in res)} of {len(res)} runs did what the plan says")
    sys.exit(any(not x["ok"] for x in res))


if __name__ == "__main__":
    main()
