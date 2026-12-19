"""Render the README results section from the committed result files.

The block between ``<!-- RESULTS:BEGIN -->`` and ``<!-- RESULTS:END -->`` is generated, so
every number in it comes from results/*.json. ``--check`` exits 1 if the README differs
(the test suite runs the same comparison).
Usage: python tools/render_readme.py --write | --check
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEGIN, END = "<!-- RESULTS:BEGIN -->", "<!-- RESULTS:END -->"


def _load(name: str) -> dict:
    return json.loads((ROOT / "results" / name).read_text())


def _ms(d: dict) -> str:
    return f"{d['median_ms']:.2f} / {d['p95_ms']:.2f}"


def render() -> str:
    s = _load("test_summary.json")
    t = _load("trace_matrix.json")
    m = _load("measurements.json")
    can, doip, xcp = m["uds_can_direct"], m["doip"], m["xcp"]
    frames = (ROOT / "results" / "session.candump.log").read_text().strip().splitlines()
    n = m["samples_per_uds_measurement"]
    lines = [
        BEGIN,
        "",
        "### Test cases and traceability",
        "",
        "| Item | Result | Source |",
        "|---|---|---|",
        f"| Test cases passed | **{s['passed']} / {s['total']}** in {len(s['suites'])} suites "
        f"| [`test_report.md`](results/test_report.md) |",
        f"| Requirements (doorstop `SYS`) with all linked tests passing | **{t['requirements_passed']} / "
        f"{t['requirements']}** | [`trace_matrix.md`](results/trace_matrix.md) |",
        f"| Requirement-test links / untraced requirements / orphan tests | {t['links']} / "
        f"{len(t['untraced_requirements'])} / {len(t['orphan_tests'])} | `trace_matrix.json` |",
        "",
        "| Suite | Passed / total |",
        "|---|---|",
    ]
    lines += [f"| `{f}` | {c.get('passed', 0)} / {c['total']} |" for f, c in s["suites"].items()]
    lines += [
        "",
        f"### Timing measured on the host (simulation, n = {n} requests per row unless noted)",
        "",
        "Median / p95 in ms, from [`measurements.json`](results/measurements.json). These are Python "
        "processes on one PC over the python-can virtual bus and localhost sockets: they show the "
        "behaviour of this simulation, not of a CAN controller or an ECU.",
        "",
        "| Path | Request | Median / p95 (ms) |",
        "|---|---|---|",
        f"| UDS over ISO-TP (virtual CAN) | TesterPresent 3E 00 (single frame) | {_ms(can['tester_present_sf'])} |",
        f"| UDS over ISO-TP (virtual CAN) | ReadDID F190, 20-byte multi-frame response | "
        f"{_ms(can['read_vin_multiframe'])} |",
        f"| UDS over ISO-TP (virtual CAN) | ReadDID 4003+4004, 69-byte response | {_ms(can['read_cells_69B'])} |",
        f"| DoIP -> gateway (local) | TesterPresent to 0x1000 | {_ms(doip['gateway_local_tester_present'])} |",
        f"| DoIP -> gateway -> CAN | TesterPresent to BMS 0x1001 | {_ms(doip['routed_bms_tester_present'])} |",
        f"| DoIP -> gateway -> CAN | ReadDID 4003+4004 from BMS | {_ms(doip['routed_bms_read_cells_69B'])} |",
        f"| DoIP | diagnostic message -> 0x8002 ACK | {_ms(doip['diag_ack'])} |",
        f"| XCP on UDP | SHORT_UPLOAD 4 bytes | {_ms(xcp['short_upload_round_trip'])} |",
        "",
        "| Measurement | Value |",
        "|---|---|",
    ]
    r78 = can["routine_0x78"]
    b8, b0 = can["isotp_4095B"]["bs_8"], can["isotp_4095B"]["bs_0"]
    tm = m["uds_timers"]
    x10, x100 = xcp["event_10ms"], xcp["event_100ms"]
    lat, j, lin = m["dtc_latency"], m["j1939"], m["lin"]
    lines += [
        f"| 300 ms routine: first NRC 0x78 after / final response after (P2server = {r78['p2_server_ms']} ms) "
        f"| {r78['first_0x78']['median_ms']:.2f} ms / {r78['final']['median_ms']:.1f} ms (median, n = "
        f"{r78['final']['n']}) |",
        f"| ISO-TP 4095-byte transfer, receiver BS 8 / BS 0 | {b8['median_ms']:.1f} ms / {b0['median_ms']:.1f} ms "
        f"({b8['can_frames']} / {b0['can_frames']} frames; computed at 500 kbit/s without stuff bits: "
        f"{b8['computed_500k_bus_ms']} / {b0['computed_500k_bus_ms']} ms) |",
        f"| S3server timeout, configured {tm['s3_configured_s']} s | fell back to default session after "
        f"{tm['s3_measured_s']} s |",
        f"| Security-access lockout, configured {tm['lockout_configured_s']} s | seed accepted again after "
        f"{tm['lockout_released_after_s']} s |",
        f"| Gateway lost-communication DTC (P2client {doip['gateway_p2_client_ms']} ms) | set "
        f"{doip['gateway_lost_comm_dtc_after_ms']} ms after the request to a silent BMS |",
        f"| DoIP alive-check takeover (timeout {doip['alive_check_takeover']['alive_check_timeout_s']} s) | "
        f"new tester activated after {doip['alive_check_takeover']['activation_ms']} ms |",
        f"| XCP DAQ 10 ms event, {x10['signals']} signals, {xcp['daq_duration_s']:.0f} s | {x10['samples']} DTOs, "
        f"{x10['rate_hz']} Hz, mean period {x10['mean_period_ms']} ms, std {x10['period_std_ms']} ms, "
        f"p99 deviation {x10['period_p99_dev_ms']} ms |",
        f"| XCP DAQ 100 ms event, {x100['signals']} signals | {x100['samples']} DTOs, {x100['rate_hz']} Hz, "
        f"mean period {x100['mean_period_ms']} ms, std {x100['period_std_ms']} ms |",
        f"| XCP lost DTOs (slave counter gaps) | {xcp['slave_ctr_gaps']} |",
        f"| XCP calibration DOWNLOAD (over-temp limit 150 -> 120 degC, motor at 130 degC) -> DTC testFailed "
        f"| {xcp['calibration_to_dtc_ms']} ms |",
        f"| Fault injection -> testFailed: cell over-voltage (debounce 3 x 10 ms) | {lat['cell_overvoltage_debounce3_ms']} ms |",
        f"| Fault injection -> testFailed: BMS status frame stopped (50 ms timeout + debounce 10) | "
        f"{lat['inverter_bms_timeout_ms']} ms |",
        f"| Fault injection -> testFailed: LIN pump silent (5 missed 20 ms polls) | {lat['lin_pump_no_response_ms']} ms |",
        f"| J1939 DM1 over BAM: sessions / TP.DT gap min-max / errors | {j['dm1_bam_sessions']} / "
        f"{j['bam_gap_min_ms']}-{j['bam_gap_max_ms']} ms / {j['bam_errors']} |",
        f"| J1939 EEC1 broadcast period | {j['eec1_mean_period_ms']} ms over {j['eec1_frames']} frames |",
        f"| LIN 4-byte frame at {lin['baud']} bit/s: nominal / max (computed) | {lin['status_frame_4B_nominal_ms']} / "
        f"{lin['status_frame_4B_max_ms']} ms in {lin['slot_ms']:.0f} ms slots |",
        f"| Scripted DoIP session, CAN frames logged | {len(frames)} "
        f"([`session.candump.log`](results/session.candump.log), "
        f"[`session_transcript.md`](results/session_transcript.md)) |",
        "",
        f"Host: Python {m['host']['python']}, {m['host']['system']}, {m['host']['cpus']} logical CPUs. "
        f"Simulation tick overruns during the J1939 run: {m['sim']['overruns']} of {m['sim']['ticks']}.",
        "",
        END,
    ]
    return "\n".join(lines)


def current_block(text: str) -> str:
    mt = re.search(re.escape(BEGIN) + ".*?" + re.escape(END), text, re.S)
    return mt.group(0) if mt else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    a = ap.parse_args()
    readme = ROOT / "README.md"
    text = readme.read_text()
    block = render()
    if a.check:
        ok = current_block(text) == block
        print("README results block", "matches" if ok else "DIFFERS from", "results/")
        return 0 if ok else 1
    if BEGIN not in text:
        raise SystemExit("README has no results markers")
    readme.write_text(text.replace(current_block(text), block))
    return 0


if __name__ == "__main__":
    sys.exit(main())
