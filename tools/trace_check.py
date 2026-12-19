"""Requirement <-> test trace matrix from the doorstop requirements and a pytest run.

Reads the SYS document with doorstop's API and the per-test JSON written by
``pytest --vds-results``. Fails (exit 1) when
  * an active requirement has no test case, or none of its test cases passed,
  * a test case traces to an ID that is not an active requirement (orphan test),
  * any test case failed.
Writes results/trace_matrix.md and results/trace_matrix.json.

Usage: python tools/trace_check.py --results results/test_results.json [--out-dir results]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import doorstop

ROOT = Path(__file__).resolve().parents[1]


def load_requirements() -> list[dict]:
    tree = doorstop.build(cwd=str(ROOT), root=str(ROOT))
    doc = tree.find_document("SYS")
    reqs = []
    for item in doc.items:
        if not item.active or not item.normative:
            continue
        reqs.append(
            {
                "id": str(item.uid),
                "level": str(item.level),
                "header": item.header,
                "text": " ".join(item.text.split()),
            }
        )
    return reqs


def build(reqs: list[dict], tests: list[dict]) -> dict:
    req_ids = {r["id"] for r in reqs}
    per_req = {r["id"]: [] for r in reqs}
    orphans, unknown, failed = [], [], []
    for t in tests:
        ids = t.get("requirements", [])
        if not ids:
            orphans.append(t["nodeid"])
        for rid in ids:
            if rid in per_req:
                per_req[rid].append(t)
            else:
                unknown.append((t["nodeid"], rid))
        if t["outcome"] == "failed":
            failed.append(t["nodeid"])
    rows = []
    untraced, unverified = [], []
    for r in reqs:
        ts = per_req[r["id"]]
        passed = sum(1 for t in ts if t["outcome"] == "passed")
        if not ts:
            untraced.append(r["id"])
        elif not passed:
            unverified.append(r["id"])
        rows.append(
            {
                **r,
                "tests": [t["nodeid"] for t in ts],
                "passed": passed,
                "total": len(ts),
                "status": "PASS" if ts and passed == len(ts) else ("UNTRACED" if not ts else "FAIL"),
            }
        )
    return {
        "requirements": len(reqs),
        "requirements_covered": sum(1 for r in rows if r["total"]),
        "requirements_passed": sum(1 for r in rows if r["status"] == "PASS"),
        "tests": len(tests),
        "tests_passed": sum(1 for t in tests if t["outcome"] == "passed"),
        "links": sum(len(t.get("requirements", [])) for t in tests),
        "untraced_requirements": untraced,
        "unverified_requirements": unverified,
        "orphan_tests": orphans,
        "unknown_requirement_ids": [f"{n} -> {r}" for n, r in unknown],
        "failed_tests": failed,
        "rows": rows,
        "req_ids_known": sorted(req_ids),
    }


def to_markdown(m: dict) -> str:
    out = [
        "# Requirement trace matrix",
        "",
        f"{m['requirements']} requirements (doorstop document `SYS`), {m['tests']} test cases, "
        f"{m['links']} requirement links. Requirements with all linked test cases passing: "
        f"{m['requirements_passed']}/{m['requirements']}.",
        "",
        f"Untraced requirements: {len(m['untraced_requirements'])}. "
        f"Orphan test cases: {len(m['orphan_tests'])}. "
        f"Unknown requirement IDs: {len(m['unknown_requirement_ids'])}. "
        f"Failed test cases: {len(m['failed_tests'])}.",
        "",
        "| ID | Level | Requirement | Tests (passed/total) | Status |",
        "|---|---|---|---|---|",
    ]
    for r in m["rows"]:
        out.append(
            f"| {r['id']} | {r['level']} | {r['header']} | {r['passed']}/{r['total']} | {r['status']} |"
        )
    out += ["", "## Test cases per requirement", ""]
    for r in m["rows"]:
        out.append(f"### {r['id']} {r['header']}")
        out.append("")
        out.append(r["text"])
        out.append("")
        out += [f"- `{t}`" for t in r["tests"]]
        out.append("")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=str(ROOT / "results" / "test_results.json"))
    ap.add_argument("--out-dir", default=str(ROOT / "results"))
    a = ap.parse_args()
    tests = json.loads(Path(a.results).read_text())["tests"]
    m = build(load_requirements(), tests)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    slim = {k: v for k, v in m.items() if k not in ("rows", "req_ids_known")}
    slim["matrix"] = {r["id"]: r["tests"] for r in m["rows"]}
    (out / "trace_matrix.json").write_text(json.dumps(slim, indent=1) + "\n")
    (out / "trace_matrix.md").write_text(to_markdown(m) + "\n")
    problems = (
        m["untraced_requirements"]
        + m["unverified_requirements"]
        + m["orphan_tests"]
        + m["unknown_requirement_ids"]
        + m["failed_tests"]
    )
    print(
        f"requirements {m['requirements']}, covered {m['requirements_covered']}, "
        f"passed {m['requirements_passed']}; tests {m['tests']} ({m['tests_passed']} passed); "
        f"problems {len(problems)}"
    )
    for p in problems:
        print("  PROBLEM:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
