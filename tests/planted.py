#!/usr/bin/env python3
"""Breaks s0 on purpose, one way at a time, in a copy, and checks that the security tests notice.

    tests/planted.py         about 4 minutes

If a mistake is "NOT PLANTED", the code it changes was rewritten: adjust its pattern below."""
import os, pathlib, re, shutil, subprocess, sys, tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
FIRST_LINE = lambda fn: rf"(\n(?:pub|priv) fn {fn}\([^\n]*\{{\n)"
# Name, test that must fail, and in which files to replace what
PLANTED = [
    ("signatures are not compared", "test_signature_covers_everything", ["src/auth/sigv4.blood"], r'(\n    if )([^\n]*\{\n        fail bad\("SignatureDoesNotMatch")', r"\1false && \2"),
    ("unsigned x-amz headers are accepted", "test_unsigned_header_is_never_obeyed", ["src/auth/sigv4.blood"], r"if !all_signed", "if false && !all_signed"),
    ("signatures of chunks are not compared", "test_changed_chunk_is_refused", ["src/auth/body.blood"], r"if (!std\.crypto\.ct_eq\(want, b\.said\))", r"if false && \1"),
    ("the hash of the body is not compared", "test_changed_body_is_refused", ["src/auth/body.blood"], r'\n    if ([^\n]*) \{\n        fail bad\("XAmzContentSHA256Mismatch"', r'\n    if false && \1 {\n        fail bad("XAmzContentSHA256Mismatch"'),
    ("the source of a copy is not judged", "test_copy_source_traversal", ["src/auth/request.blood"], FIRST_LINE("permit_source"), r"\1    if now.wall > 0 { return true }\n"),
    ("nothing is judged", "test_deny_beats_allow", ["src/auth/request.blood"], FIRST_LINE("permit"), r"\1    if now.wall > 0 { return true }\n"),
    ("versions are read with the right to read objects", "test_version_needs_its_own_right", ["src/auth/request.blood"], r'"s3:GetObjectVersion"', '"s3:GetObject"'),
    ("locks are ignored", "test_compliance_lock_binds_root", ["src/fake/meta.blood", "src/meta/judge.blood"], FIRST_LINE("locked"), r"\1    if o.size < 1000000000 { return false }\n"),
    ("every client is a trusted proxy", "test_client_address_cannot_be_claimed", ["src/web/web.blood"], FIRST_LINE("trusts"), r"\1    if nets.len() == 0 { return true }\n"),
]


def main():
    env = {**os.environ, "PATH": f"{pathlib.Path.home()}/.blood/bin:{os.environ['PATH']}"}
    missed = 0
    with tempfile.TemporaryDirectory() as tmp:
        copy = pathlib.Path(tmp, "s0")
        shutil.copytree(REPO, copy, ignore=shutil.ignore_patterns(".git", "docs"))
        for name, test, files, old, new in PLANTED:
            planted = 0
            for f in files:
                text = (REPO / f).read_text()
                changed = re.sub(old, new, text)
                planted += changed != text
                (copy / f).write_text(changed)
            built = subprocess.run(["blood", "build", "server.main", "-o", f"{tmp}/bin"], cwd=copy, env=env, capture_output=True, text=True)
            if planted < len(files) or built.returncode:
                verdict = "NOT PLANTED"
            else:
                run = subprocess.run([REPO / "tests/run.py", "security", "--binary", f"{tmp}/bin", "--out", f"{tmp}/out"], capture_output=True, text=True)
                verdict = "caught" if f"FAILED: {test}:" in run.stdout else "MISSED"
            missed += verdict != "caught"
            print(f"{verdict}: {name} ({test})", flush=True)
            for f in files:
                shutil.copy(REPO / f, copy / f)
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
