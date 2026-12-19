"""Turn the per-test JSON from ``pytest --vds-results`` into a Markdown and an HTML test report
plus a small summary (results/test_summary.json) that the README numbers are checked against.

Usage: python tools/report.py [--results results/test_results.json] [--out-dir results]
"""

from __future__ import annotations

import argparse
import html
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SUITES = {
    "test_description.py": "Diagnostic description (YAML) and DID codecs",
    "test_dtc.py": "Fault memory: status byte, debounce, aging, healing",
    "test_uds_services.py": "UDS services and NRCs (in-process)",
    "test_isotp.py": "ISO-TP on the virtual CAN bus",
    "test_doip.py": "DoIP entity and gateway routing",
    "test_scenarios.py": "End-to-end fault injection over DoIP -> CAN/LIN",
    "test_xcp.py": "XCP on Ethernet (UDP)",
    "test_lin.py": "LIN 2.x frame layer and coolant pump",
    "test_j1939.py": "J1939 identifiers, DM1, BAM",
    "test_results_consistency.py": "Verification evidence and README numbers",
}


def summarize(data: dict) -> dict:
    tests = data["tests"]
    by_suite: dict[str, Counter] = defaultdict(Counter)
    for t in tests:
        f = t["nodeid"].split("::")[0].split("/")[-1]
        by_suite[f][t["outcome"]] += 1
    outcomes = Counter(t["outcome"] for t in tests)
    return {
        "total": len(tests),
        "passed": outcomes.get("passed", 0),
        "failed": outcomes.get("failed", 0),
        "skipped": outcomes.get("skipped", 0),
        "suites": {k: dict(v) | {"total": sum(v.values())} for k, v in sorted(by_suite.items())},
        "python": data.get("python"),
        "suite_wall_time_s": data.get("wall_time_s"),
    }


def markdown(data: dict, s: dict) -> str:
    out = [
        "# Diagnostic test report",
        "",
        f"{s['total']} test cases: {s['passed']} passed, {s['failed']} failed, {s['skipped']} skipped "
        f"(Python {s['python']}, suite wall time {s['suite_wall_time_s']} s).",
        "",
        "| Suite | Scope | Passed | Total |",
        "|---|---|---|---|",
    ]
    for f, c in s["suites"].items():
        out.append(f"| `{f}` | {SUITES.get(f, '')} | {c.get('passed', 0)} | {c['total']} |")
    out += [
        "",
        "## Test cases",
        "",
        "| Test case | Requirements | Result | Duration (s) |",
        "|---|---|---|---|",
    ]
    for t in data["tests"]:
        name = t["nodeid"].split("::", 1)[1]
        out.append(
            f"| `{name}`<br>{t['description']} | {', '.join(t['requirements'])} | "
            f"{t['outcome'].upper()} | {t['duration']:.3f} |"
        )
    return "\n".join(out) + "\n"


def html_report(data: dict, s: dict) -> str:
    rows = []
    for t in data["tests"]:
        color = {"passed": "#1a7f37", "failed": "#cf222e"}.get(t["outcome"], "#9a6700")
        rows.append(
            f"<tr><td><code>{html.escape(t['nodeid'])}</code><br><small>{html.escape(t['description'])}</small></td>"
            f"<td>{html.escape(', '.join(t['requirements']))}</td>"
            f"<td style='color:{color};font-weight:600'>{t['outcome'].upper()}</td>"
            f"<td>{t['duration']:.3f}</td></tr>"
        )
    suites = "".join(
        f"<tr><td><code>{html.escape(f)}</code></td><td>{html.escape(SUITES.get(f, ''))}</td>"
        f"<td>{c.get('passed', 0)}</td><td>{c['total']}</td></tr>"
        for f, c in s["suites"].items()
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Diagnostic test report</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;max-width:1100px}}table{{border-collapse:collapse;width:100%;margin:1rem 0}}
td,th{{border:1px solid #d0d7de;padding:4px 8px;text-align:left;vertical-align:top}}th{{background:#f6f8fa}}</style></head>
<body><h1>Diagnostic test report</h1>
<p>{s["total"]} test cases: <b>{s["passed"]} passed</b>, {s["failed"]} failed, {s["skipped"]} skipped
(Python {s["python"]}, suite wall time {s["suite_wall_time_s"]} s). All results come from the software simulation.</p>
<table><tr><th>Suite</th><th>Scope</th><th>Passed</th><th>Total</th></tr>{suites}</table>
<table><tr><th>Test case</th><th>Requirements</th><th>Result</th><th>Duration (s)</th></tr>{"".join(rows)}</table>
</body></html>
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=str(ROOT / "results" / "test_results.json"))
    ap.add_argument("--out-dir", default=str(ROOT / "results"))
    a = ap.parse_args()
    data = json.loads(Path(a.results).read_text())
    s = summarize(data)
    out = Path(a.out_dir)
    (out / "test_summary.json").write_text(json.dumps(s, indent=1) + "\n")
    (out / "test_report.md").write_text(markdown(data, s))
    (out / "test_report.html").write_text(html_report(data, s))
    print(f"{s['total']} tests, {s['passed']} passed, {s['failed']} failed")


if __name__ == "__main__":
    main()
