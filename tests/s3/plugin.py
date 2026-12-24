"""A pytest plugin for the Ceph suite. No test and no assertion is changed.

- Only the tests named in $S0_TESTS run.
- Every test gets its own bucket prefix, so that a bucket which one test
  can't delete doesn't fail all later tests on the same worker."""
import os

import pytest
import s3tests.functional as functional


def short(nodeid):
    return nodeid.split("/")[-1]


def pytest_collection_modifyitems(config, items):
    wanted = set(open(os.environ["S0_TESTS"]).read().split("\n"))
    skipped = [i for i in items if short(i.nodeid) not in wanted]
    items[:] = [i for i in items if short(i.nodeid) in wanted]
    config.hook.pytest_deselected(items=skipped)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    if getattr(functional, "prefix", None):
        functional.prefix = functional.choose_bucket_prefix(template="s0-{random}-")
