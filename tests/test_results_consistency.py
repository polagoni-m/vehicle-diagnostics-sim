"""Verification evidence: committed results are complete and the README numbers match them."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
sys.path.insert(0, str(ROOT / "tools"))

import render_readme  # noqa: E402
import trace_check  # noqa: E402


def load(name):
    return json.loads((RESULTS / name).read_text())


@pytest.mark.req("SYS-040")
def test_readme_results_block_matches_committed_results():
    """The generated README results block equals a fresh render from results/*.json."""
    text = (ROOT / "README.md").read_text()
    assert render_readme.current_block(text) == render_readme.render()


@pytest.mark.req("SYS-040")
def test_committed_results_are_consistent():
    """Committed summary, per-test results and trace matrix describe the same run; reports exist."""
    data = load("test_results.json")
    summary = load("test_summary.json")
    trace = load("trace_matrix.json")
    assert summary["total"] == len(data["tests"]) == trace["tests"]
    assert summary["passed"] == sum(t["outcome"] == "passed" for t in data["tests"]) == trace["tests_passed"]
    assert trace["requirements"] == len(trace_check.load_requirements())
    for name in ("test_report.md", "test_report.html", "trace_matrix.md", "session.candump.log"):
        assert (RESULTS / name).stat().st_size > 0


@pytest.mark.req("SYS-040")
def test_doorstop_requirements_all_traced_by_this_suite(request):
    """Every active doorstop requirement is referenced by at least one collected test case."""
    reqs = {r["id"] for r in trace_check.load_requirements()}
    assert 25 <= len(reqs) <= 40
    seen = set()
    for item in request.session.items:
        for m in item.iter_markers("req"):
            seen.update(m.args)
    assert reqs <= seen, sorted(reqs - seen)
    assert seen <= reqs, sorted(seen - reqs)


@pytest.mark.req("SYS-040")
def test_measurements_within_requirement_limits():
    """Committed measurements respect the requirement limits (0x78 within P2, DAQ within 10 %, BAM 50-200 ms)."""
    m = load("measurements.json")
    r78 = m["uds_can_direct"]["routine_0x78"]
    assert r78["first_0x78"]["max_ms"] < r78["p2_server_ms"]
    for ev, nominal in (("event_10ms", 10.0), ("event_100ms", 100.0)):
        assert abs(m["xcp"][ev]["mean_period_ms"] - nominal) / nominal < 0.10
    assert 50.0 <= m["j1939"]["bam_gap_min_ms"] and m["j1939"]["bam_gap_max_ms"] <= 200.0
    assert m["xcp"]["slave_ctr_gaps"] == 0 and m["j1939"]["bam_errors"] == 0


@pytest.mark.req("SYS-040")
def test_candump_log_format():
    """The session log uses the candump -L line format and contains UDS on 0x7E1/0x7E9."""
    lines = (RESULTS / "session.candump.log").read_text().strip().splitlines()
    import re

    pat = re.compile(r"^\(\d{10}\.\d{6}\) vcan0 [0-9A-F]{3}#[0-9A-F]{16}$")
    assert all(pat.match(line) for line in lines), lines[:3]
    ids = {line.split()[2].split("#")[0] for line in lines}
    assert {"7E1", "7E9", "7E2", "7EA"} <= ids
