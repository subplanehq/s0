#!/usr/bin/env python3
"""Breaks s0 on purpose, one way at a time, in a copy, and checks that the attack notices.

    tests/attack/planted.py [WORD]        needs root. About 2 minutes for each mistake

If a mistake is "NOT PLANTED", the code it changes was rewritten: adjust its pattern below."""
import os, pathlib, re, shutil, subprocess, sys, tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
FROZEN = "freeze,stutter,alone,oneway"
CUT = "alone,split,kill,crashloop,behind"
PLANTED = [
    # Without the second change this isn't seen: a cut off leader gives up before there can be another one.
    ("an old leader answers reads without asking the others", FROZEN, ["src/raft/raft.blood", "src/raft/lead.blood"],
     r"(\n        \.Confirm => \{\n)|if heard \+ PATIENCE < now \{", lambda m: m[1] + "            if r.led { out.reply(from, id, .LogEv { e: .ReadOk { clock: r.now.wall } }); return }\n" if m[1] else "if heard + 60 * PATIENCE < now {"),
    ("the leader confirms writes alone", CUT, ["src/raft/lead.blood"], r"let to = std\.num\.min\(most, ship_limit\(r\)\)", "let to = std.num.max(most, r.durable)"),
    ("a voter elects a leader with an older log", "behind", ["src/raft/vote.blood"], r"let newer = ", "let newer = last.index > 0 || "),
    ("changes to one key don't wait for each other", "none", ["src/meta/gate.blood"], r"free = q\.waiting\.is_empty\(\) && !q\.alone && !p\.alone", "free = true"),
    ("rights are taken from old policies", "none", ["src/meta/query.blood", "src/meta/meta.blood"], r"if docs != 0 && docs < ((?:a\.)?s)\.docs_ver", r"if docs == 99999999 && docs < \1.docs_ver"),
    ("a request that is sent again is done again", "behind,kill -clients 40", ["src/meta/state.blood"], r"if s\.answers\.find\(asked\(r\)\) is", "if s.answers.bytes > 1 << 60 && s.answers.find(asked(r)) is"),
    ("a listing leaves out a key now and then", "none", ["src/meta/query.blood"],
     r"(    let sc = paged\(s, q, later\(all, within\(CURRENT, [^\n]*\n    while sc\.next[^\n]*\n        if [^\n]*\.deleted) \{", r"\1 || s.at.index % 50 == 0 {"),
]


def main():
    env = {**os.environ, "PATH": f"{pathlib.Path.home()}/.blood/bin:{os.environ['PATH']}"}
    missed = 0
    with tempfile.TemporaryDirectory() as tmp:
        copy = pathlib.Path(tmp, "s0")
        shutil.copytree(REPO, copy, ignore=shutil.ignore_patterns(".git"))
        subprocess.run(["go", "build", "-o", f"{tmp}/attack", "."], cwd=REPO / "tests/attack", check=True)
        for name, faults, files, old, new in PLANTED:
            if len(sys.argv) > 1 and sys.argv[1] not in name:
                continue
            planted = 0
            for f in files:
                text = (REPO / f).read_text()
                changed = re.sub(old, new, text)
                planted += changed != text
                (copy / f).write_text(changed)
            built = subprocess.run(["blood", "build", "server.main", "-o", f"{tmp}/bin"], cwd=copy, env=env, capture_output=True, text=True)
            if planted < len(files) or built.returncode:
                verdict, said = "NOT PLANTED", built.stderr[:500]
            else:
                # Whether the right moment comes is up to chance.
                for _ in range(3):
                    shutil.rmtree(f"{tmp}/out", ignore_errors=True)
                    run = subprocess.run([f"{tmp}/attack", "-binary", f"{tmp}/bin", "-out", f"{tmp}/out", "-faults", *faults.split(), "-time", "60s" if faults != "none" else "10s"], capture_output=True, text=True)
                    if run.returncode == 1:
                        break
                verdict = "caught" if run.returncode == 1 else "MISSED"
                said = next((l for l in run.stdout.splitlines() if l.startswith("WRONG") or " WRONG: " in l), run.stdout[-300:] + run.stderr)
            missed += verdict != "caught"
            print(f"{verdict}: {name}\n    {said[:300]}", flush=True)
            shutil.rmtree(f"{tmp}/out", ignore_errors=True)
            for f in files:
                shutil.copy(REPO / f, copy / f)
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
