#!/usr/bin/env python3
"""Tests a real s0 server from the outside. See README.md.

    tests/run.py                    everything
    tests/run.py s3                 the required tests of the Ceph S3 suite
    tests/run.py s3 -k lifecycle    only those with "lifecycle" in their name or area
    tests/run.py security           attacks that worked on other servers
    tests/run.py clients            aws, mc, rclone, restic, s3cmd
    tests/run.py --data             the same with the data on disk
    tests/run.py --cluster          the same against a cluster of three processes
    tests/run.py s3 --accept        makes the failures of this run the known ones
"""
import argparse, base64, collections, json, os, pathlib, re, shutil, subprocess, sys, time, venv

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
CACHE = pathlib.Path(os.environ.get("S0_TEST_CACHE", pathlib.Path.home() / ".cache/s0-tests"))
CEPH = "b28cdfb7f19bb1a53da670660765043b704ed295"
REQUIRED = REPO / "docs/spikes/08-s3-compatibility/required-tests.txt"
KNOWN = HERE / "s3/known-failures.txt"
# These get a server of their own. The first lists all buckets of a user and wants to see none.
# The second wants customer keys to be refused in new buckets, which all other tests with such keys contradict.
ALONE = ["test_s3.py::test_list_buckets_paginated", "test_s3.py::test_bucket_blocks_sse_c_by_default"]
PARTS = ["s3", "security", "clients"]
OPTIONS = {"s3": ["--customer-keys-over-http", "--lifecycle-day", "10"], "security": ["--customer-keys-over-http"], "clients": []}


def enter_venv():
    """Installs the Python packages once, then runs this script with them."""
    home = CACHE / "venv"
    python = home / "bin/python"
    wanted = (HERE / "requirements.txt").read_text()
    stamp = home / "installed.txt"
    if not stamp.exists() or stamp.read_text() != wanted:
        print("installing the Python packages", flush=True)
        venv.create(home, with_pip=True, clear=True)
        subprocess.run([python, "-m", "pip", "-q", "--disable-pip-version-check", "install", "-r", HERE / "requirements.txt"], check=True)
        stamp.write_text(wanted)
    if pathlib.Path(sys.prefix) != home:
        os.execv(python, [str(python), *sys.argv])


def ceph_suite():
    home = CACHE / "ceph"
    suite = home / "src/test/rgw/s3-tests"
    git = lambda *a: subprocess.run(["git", "-C", home, *a], check=True)
    if not (suite / "pytest.ini").exists():
        print("fetching the Ceph suite", flush=True)
        shutil.rmtree(home, ignore_errors=True)
        home.mkdir(parents=True)
        git("init", "-q")
        git("remote", "add", "origin", "https://github.com/ceph/ceph")
        git("sparse-checkout", "set", "src/test/rgw/s3-tests")
        git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", CEPH)
        git("checkout", "-q", "FETCH_HEAD")
    return suite


class Servers:
    """Starts servers with the options a part needs, in memory or on fresh data folders."""

    def __init__(self, binary, out, on_disk, cluster):
        self.binary, self.out, self.on_disk, self.cluster = binary, out, on_disk, cluster
        self.keys = out / "keys"
        lines = [f"{name} 1 raw {base64.b64encode(os.urandom(32)).decode()}" for name in ("s0", "testkey-1", "testkey-2")]
        self.keys.touch(mode=0o600)
        self.keys.write_text("\n".join(["s0-keys 1", *lines, ""]))

    def start(self, name, *options):
        from server import Cluster, Server
        log, folder = self.out / f"{name}-server.log", self.out / f"{name}-data"
        if self.on_disk or self.cluster:
            folder.mkdir()
        if self.cluster:
            return Cluster(self.binary, log, folder, options)
        return Server(self.binary, log, [*(["--data", str(folder)] if self.on_disk else ["--memory"]), *options])


def ceph_config(server, main, alt, tenant):
    def section(title, u, mail, extra=""):
        return (f"[{title}]\ndisplay_name = {u['name']}\nuser_id = {u['id']}\nemail = {mail}@example.com\n"
                f"access_key = {u['access']}\nsecret_key = {u['secret']}\n{extra}")
    return (f"[DEFAULT]\nhost = localhost\nport = {server.port}\nis_secure = False\nssl_verify = False\n"
            "[fixtures]\nbucket prefix = s0-{random}-\niam name prefix = s3-tests-\niam path prefix = /s3-tests/\n"
            + section("s3 main", main, "main", "api_name = us-east-1\nkms_keyid = testkey-1\nkms_keyid2 = testkey-2\nlc_debug_interval = 10\n")
            + section("s3 alt", alt, "alt")
            + section("s3 tenant", tenant, "tenant", "tenant =\n")
            + section("iam", server.root, "root")
            + section("iam root", server.root, "root")
            + section("iam alt root", server.root, "root"))


def outcomes(report):
    """Test name -> (passed, first line of the reason), from a pytest report log."""
    out = {}
    if not report.exists():
        return out
    for line in open(report):
        d = json.loads(line)
        if d.get("$report_type") != "TestReport":
            continue
        name = d["nodeid"].split("/")[-1]
        if d["when"] == "call" or (d["when"] == "setup" and d["outcome"] != "passed"):
            r = d.get("longrepr")
            text = r if isinstance(r, str) else ((r or {}).get("reprcrash") or {}).get("message", "") if not isinstance(r, list) else r[-1]
            out[name] = (d["outcome"] == "passed", (text or d["outcome"]).split("\n")[0][:200])
    return out


def pytest(args, log, env, cwd):
    with open(log, "wb") as f:
        return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "--tb=short", *map(str, args)],
                              stdout=f, stderr=f, env={**os.environ, **env}, cwd=cwd).returncode


def ceph_run(server, suite, tests, name, workers, out):
    """Runs these tests as fresh users. Returns their outcomes."""
    from server import OWN_BUCKETS, make_user
    names, conf, report = out / f"{name}-tests.txt", out / f"{name}.conf", out / f"{name}.jsonl"
    names.write_text("\n".join(tests))
    conf.write_text(ceph_config(server, *(make_user(server.url, server.root, f"{name}-{n}", OWN_BUCKETS) for n in ("main", "alt", "tenant"))))
    env = {"S3TEST_CONF": str(conf), "S0_TESTS": str(names), "PYTHONPATH": f"{HERE / 's3'}:{suite}", "AWS_EC2_METADATA_DISABLED": "true"}
    files = sorted({"s3tests/functional/" + t.split("::")[0] for t in tests})
    pytest(["-p", "plugin", "--timeout", 100, "-n", workers, "--report-log", report, *files], out / f"{name}.log", env, suite)
    return outcomes(report)


def run_s3(server, servers, out, only, accept):
    suite = ceph_suite()
    area = dict(re.split(r" # ", l, maxsplit=1) for l in REQUIRED.read_text().splitlines() if l and not l.startswith("#"))
    chosen = {t: a for t, a in area.items() if only.lower() in f"{t} {a}".lower()}
    if not chosen:
        raise SystemExit(f"no required test matches {only!r}")
    together = [t for t in chosen if t not in ALONE]
    first = ceph_run(server, suite, together, "s3", 4, out) if together else {}
    if len(together) < len(chosen):
        other = servers.start("s3-alone", *OPTIONS["s3"], "--keys", str(servers.keys), "--block-customer-keys")
        try:
            first |= ceph_run(other, suite, [t for t in chosen if t in ALONE], "s3-alone", 0, out)
        finally:
            other.stop()
    # Failures get a second try, as spike 8 gave other servers. With few of them, one at a time.
    again = [t for t in together if t in first and not first[t][0]]
    second = ceph_run(server, suite, again, "s3-again", 0 if len(again) < 40 else 4, out) if again else {}
    final = {t: second.get(t) or first.get(t, (False, "did not run")) for t in chosen}
    unstable = sorted(t for t in again if final[t][0])
    failed = sorted(t for t in chosen if not final[t][0])

    known = {l for l in KNOWN.read_text().splitlines() if l and not l.startswith("#")} if KNOWN.exists() else set()
    new = [t for t in failed if t not in known]
    fixed = sorted(t for t in known if t in chosen and final[t][0])
    by_area = collections.defaultdict(list)
    for t, a in chosen.items():
        by_area[a.removesuffix(", check on AWS")].append(t)
    with open(out / "s3-failures.md", "w") as f:
        for a, tests in sorted(by_area.items()):
            bad = [t for t in sorted(tests) if not final[t][0]]
            print(f"  {len(tests) - len(bad):3} of {len(tests):3}  {a}")
            if bad:
                print(f"\n## {a}: {len(bad)} of {len(tests)} fail\n", file=f)
                for t in bad:
                    print(f"- `{t}`: {final[t][1]}", file=f)
    print(f"s3: {len(chosen) - len(failed)} of {len(chosen)} passed, {len(failed)} failed, {len(new)} new failures, "
          f"{len(fixed)} fixed, {len(unstable)} passed only when repeated")
    for title, tests in (("new failure", new), ("fixed", fixed), ("unstable", unstable)):
        for t in tests[:40]:
            print(f"  {title}: {t}")
        if len(tests) > 40:
            print(f"  and {len(tests) - 40} more")
    if accept:
        kept = {t for t in known if t not in chosen} | set(failed)
        KNOWN.write_text("# Required tests that s0 doesn't pass yet. Written by `tests/run.py s3 --accept`.\n" + "".join(f"{t}\n" for t in sorted(kept)))
        return True
    return not new


def run_folder(name, server, out, only):
    keys = out / f"{name}-server.json"
    keys.write_text(json.dumps({"url": server.url, "root": server.root, "log": str(server.log), "tools": str(CACHE / "bin")}))
    args = ["--timeout", 120, "--report-log", out / f"{name}.jsonl", "-rs"] + (["-k", only] if only else [])
    status = pytest([*args, HERE / name], out / f"{name}.log", {"S0_SERVER": str(keys), "PYTHONPATH": str(HERE)}, HERE)
    got = outcomes(out / f"{name}.jsonl")
    skipped = sum(1 for ok, why in got.values() if why.startswith("Skipped"))
    bad = [t for t, (ok, why) in got.items() if not ok and not why.startswith("Skipped")]
    print(f"{name}: {len(got) - len(bad) - skipped} of {len(got)} passed, {len(bad)} failed, {skipped} skipped")
    for t, (ok, why) in got.items():
        if not ok:
            print(f"  {'skipped' if why.startswith('Skipped') else 'FAILED'}: {t.split('::')[-1]}: {why}")
    return status == 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("parts", nargs="*", metavar="PART", help="s3, security or clients. All of them by default")
    p.add_argument("-k", default="", metavar="TEXT", help="only tests with this in their name")
    p.add_argument("--data", action="store_true", help="keep the data on disk, in the --out folder, instead of in memory")
    p.add_argument("--cluster", action="store_true", help="use three servers that form a cluster, with the data in the --out folder")
    p.add_argument("--binary", help="test this s0 instead of building one")
    p.add_argument("--accept", action="store_true", help="write the failures of the s3 part to known-failures.txt")
    p.add_argument("--out", default=str(CACHE / "last"), help="folder for logs, emptied first")
    a = p.parse_args()
    if set(a.parts) - set(PARTS):
        p.error(f"choose from {', '.join(PARTS)}")
    enter_venv()
    binary = a.binary
    if not binary:
        binary = str(REPO / ".blood/s0")
        path = f"{pathlib.Path.home()}/.blood/bin:{os.environ['PATH']}"
        subprocess.run(["blood", "build", "server.main", "-o", binary], cwd=REPO, check=True, env={**os.environ, "PATH": path})
    out = pathlib.Path(a.out)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    servers = Servers(binary, out, a.data, a.cluster)
    fine = True
    for part in a.parts or PARTS:
        started = time.time()
        server = servers.start(part, *OPTIONS[part], "--keys", str(servers.keys))
        try:
            fine &= run_s3(server, servers, out, a.k, a.accept) if part == "s3" else run_folder(part, server, out, a.k)
        finally:
            trouble = server.stop()
        if trouble:
            print(f"  FAILED: {trouble}")
            fine = False
        print(f"  {time.time() - started:.0f} s, logs in {out}", flush=True)
    return 0 if fine else 1


if __name__ == "__main__":
    sys.exit(main())
