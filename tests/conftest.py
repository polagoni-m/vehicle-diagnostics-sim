"""Shared fixtures and the requirement-trace plugin.

Every test case must carry ``@pytest.mark.req("SYS-xxx", ...)``. With
``--vds-results PATH`` the run writes one JSON record per test case
(node id, requirement IDs, outcome, duration, description) that
tools/report.py and tools/trace_check.py turn into the committed report
and trace matrix.
"""

from __future__ import annotations

import json
import platform
import re
import sys
import time
from pathlib import Path

import pytest

REQ_RE = re.compile(r"^SYS-\d{3}$")


def pytest_addoption(parser):
    parser.addoption("--vds-results", default=None, help="write per-test JSON results to this path")


def _reqs(item) -> list[str]:
    ids: list[str] = []
    for m in item.iter_markers("req"):
        ids.extend(m.args)
    return sorted(set(ids))


def pytest_collection_modifyitems(config, items):
    bad = []
    for item in items:
        ids = _reqs(item)
        if not ids or not all(REQ_RE.match(i) for i in ids):
            bad.append(item.nodeid)
    if bad:
        raise pytest.UsageError("test cases without a valid @pytest.mark.req: " + ", ".join(bad))


class _Recorder:
    def __init__(self, path: Path):
        self.path = path
        self.records: dict[str, dict] = {}
        self.t0 = time.time()

    def pytest_runtest_logreport(self, report):
        rec = self.records.setdefault(
            report.nodeid, {"nodeid": report.nodeid, "outcome": "passed", "duration": 0.0}
        )
        rec["duration"] += report.duration
        if report.failed:
            rec["outcome"] = "failed"
        elif report.skipped and rec["outcome"] != "failed":
            rec["outcome"] = "skipped"

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, items):
        for item in items:
            doc = (item.function.__doc__ or "").strip().splitlines()
            self.records[item.nodeid] = {
                "nodeid": item.nodeid,
                "requirements": _reqs(item),
                "description": doc[0] if doc else item.name,
                "outcome": "passed",
                "duration": 0.0,
            }

    def pytest_sessionfinish(self, session):
        out = {
            "python": platform.python_version(),
            "platform": sys.platform,
            "wall_time_s": round(time.time() - self.t0, 2),
            "tests": sorted(self.records.values(), key=lambda r: r["nodeid"]),
        }
        for r in out["tests"]:
            r["duration"] = round(r["duration"], 4)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(out, indent=1) + "\n")


def pytest_configure(config):
    path = config.getoption("--vds-results")
    if path:
        config.pluginmanager.register(_Recorder(Path(path)), "vds-recorder")


@pytest.fixture
def make_net():
    """Factory for a started SimNetwork; every network is stopped after the test."""
    from vds.network import NetworkConfig, SimNetwork

    nets = []

    def _make(**kw):
        net = SimNetwork(NetworkConfig(**kw)).start()
        nets.append(net)
        return net

    yield _make
    for n in nets:
        n.stop()


@pytest.fixture
def net(make_net):
    return make_net()


@pytest.fixture
def tester(net):
    """Connected, routing-activated DoIP tester on the default network."""
    from vds.doip.client import DoipClient

    c = DoipClient("127.0.0.1", net.doip.tcp_port).connect()
    assert c.activate() == 0x10
    yield c
    c.close()
