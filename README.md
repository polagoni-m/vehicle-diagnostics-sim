# vehicle-diagnostics-sim

[![CI](https://github.com/polagoni-m/vehicle-diagnostics-sim/actions/workflows/ci.yml/badge.svg)](https://github.com/polagoni-m/vehicle-diagnostics-sim/actions/workflows/ci.yml)

![Scripted DoIP/UDS session over the simulated gateway](docs/media/demo.gif)

*Replay of the committed scripted DoIP session (`results/session_transcript.md`, `results/session.candump.log`): 10 UDS requests through the simulated gateway and the 27 CAN frames on the python-can virtual bus, slowed 10x (simulation)*

A software-only EV diagnostic network (battery management system, traction inverter, central
gateway) with UDS over ISO-TP/CAN and DoIP, XCP on Ethernet, a LIN 2.x sub-bus and a J1939 DM1
broadcaster, verified by fault-injection test cases traced to doorstop requirements.

Everything runs in one Python process on one PC: CAN is the python-can `virtual` interface,
DoIP and XCP use localhost sockets, LIN is an in-process bus model. No physical bus or control
unit is involved; all numbers below are measurements of this simulation.

![XCP DAQ capture of the simulated inverter](results/xcp_daq.svg)

*Phase currents and speed sampled by the XCP master on the 10 ms DAQ event
([`xcp_daq.csv`](results/xcp_daq.csv)).*

## What is in it

| Area | Implemented | Code |
|---|---|---|
| Fault memory | ISO 14229-1 status byte (all 8 bits), counter debounce, pending/confirmed, aging and warning-indicator healing over operation cycles, snapshot records 0x01 (first) / 0x02 (latest), extended data (occurrence, aging, fault detection counter) | `src/vds/dtc.py` |
| UDS server | 0x10 (P2/P2* in response, S3 timeout), 0x11, 0x14, 0x19 sub 0x01/0x02/0x04/0x06, 0x22 (multi-DID), 0x27 seed/key with attempt counter and delay, 0x2E, 0x31 start/stop/results, 0x3E incl. suppressPosRsp, 0x85; NRCs 0x11 0x12 0x13 0x14 0x22 0x24 0x31 0x33 0x35 0x36 0x37 0x78 0x7E 0x7F; NRC suppression for functional requests | `src/vds/uds/` |
| ISO 15765-2 | SF/FF/CF/FC, block size, STmin (ms and 100 us codes), N_Bs and N_Cr timeouts, wrong-sequence-number abort, overflow FC; functional single frames on 0x7DF | `src/vds/isotp.py` |
| DoIP (ISO 13400-2) | UDP identification (plain/EID/VIN), routing activation (codes 0x00 0x01 0x02 0x03 0x06 0x10), diagnostic message with 0x8002 ACK / 0x8003 NACK (0x02 0x03 0x04), generic header NACK (0x00 0x01 0x02 0x04), alive check, initial/general inactivity, entity status, power mode | `src/vds/doip/` |
| Gateway | Routes DoIP to the BMS and inverter over ISO-TP, forwards NRC 0x78, functional address 0xE400 fan-out, lost-communication DTCs | `src/vds/gateway_router.py` |
| XCP on Ethernet | UDP slave on the inverter memory image: CONNECT, DISCONNECT, GET_STATUS, SYNCH, SET_MTA, UPLOAD, SHORT_UPLOAD, DOWNLOAD (calibration area only), dynamic DAQ with 10 ms / 100 ms events, prescaler and 4-byte timestamps; small master; interoperability test with [pyxcp](https://github.com/christoph2/pyxcp) | `src/vds/xcp/` |
| LIN 2.x | PID parity, classic/enhanced checksum, frame timing, schedule table, go-to-sleep and wakeup, node configuration ReadByIdentifier, response_error bit; coolant-pump slave whose faults set BMS DTCs | `src/vds/lin.py` |
| J1939 | PDU1/PDU2 identifiers, SPN decode, DM1 with lamp status, BAM (TP.CM/TP.DT) sender and receiver with T1 timeout, EEC1 speed broadcast | `src/vds/j1939.py` |
| ECU models | BMS: 16 cell-group voltages and temperatures, SOC, insulation resistance, pump control; inverter: speed/current profile, thermal model, XCP memory image; monitors for over/under-voltage, over-temperature, insulation, phase over-current, CAN timeout, LIN faults | `src/vds/ecus/` |
| Diagnostic description | ODX-like YAML with DIDs (type, scale, offset, access, security), DTCs (debounce, confirmation, aging, healing, snapshot DIDs, J1939 SPN/FMI) and routines; drives servers, testers and tests | `diag/ecu_description.yaml` |
| Requirements | 40 requirements in [doorstop](https://github.com/doorstop-dev/doorstop) 3.2 (`reqs/sys/`), trace matrix generated and checked on every CI run | `tools/trace_check.py` |
| Evidence | per-test JSON, Markdown/HTML test report, trace matrix, timing measurements, candump-style log of a scripted session | `results/` |

## Architecture

```mermaid
flowchart LR
    T["UDS tester<br/>(DoIP client)"] -- "DoIP TCP/UDP<br/>localhost" --> GW["Gateway 0x1000<br/>DoIP entity + UDS server"]
    GW -- "ISO-TP 0x7E1/0x7E9<br/>python-can virtual bus" --> BMS["BMS 0x1001"]
    GW -- "ISO-TP 0x7E2/0x7EA" --> INV["Inverter 0x1002"]
    BMS -- "status 0x100, 20 ms" --> INV
    BMS -- "LIN 2.x schedule<br/>0x20 cmd / 0x21 status" --> PUMP["Coolant pump<br/>LIN slave"]
    XM["XCP master"] -- "XCP on UDP" --> INV
    INV -- "J1939: DM1 (BAM), EEC1" --> J["J1939 listener"]
    YAML[("ecu_description.yaml")] -.-> GW & BMS & INV & T
    REQ[("doorstop SYS-001..040")] -.-> TC["pytest diagnostic<br/>test cases"]
    TC -.-> REP["test report +<br/>trace matrix"]
```

A test case typically: starts the network, connects a DoIP tester, injects a fault (cell
voltage, insulation resistance, motor temperature, phase current, a silent CAN node, a corrupted
ISO-TP frame, a silent LIN slave, a wrong security key), then asserts the DTC status byte,
snapshot and extended data, or the NRC, as read back through the gateway. Each test carries
`@pytest.mark.req("SYS-0xx")`; collection fails if one does not.

## How to run

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

pytest -q                                          # all diagnostic test cases
pytest -q --vds-results /tmp/run.json && \
  python tools/trace_check.py --results /tmp/run.json --out-dir /tmp   # requirement trace check
doorstop                                           # validate the requirements tree
python tools/measure.py --quick --out /tmp/m.json  # timing measurements (drop --quick for the full run)
python tools/session_log.py --out-dir /tmp         # scripted DoIP session + candump log
bash tools/regenerate_results.sh                   # regenerate results/ and the README block
```

The demo security-access key is `vds.uds.constants.demo_key`, a public rotate/xor/add function
that exists only to exercise the SecurityAccess state machine. It provides no security.

## Results

All numbers come from the committed files in [`results/`](results/) and the block below is
generated by `tools/render_readme.py`; `tests/test_results_consistency.py` fails if they differ.

<!-- RESULTS:BEGIN -->

### Test cases and traceability

| Item | Result | Source |
|---|---|---|
| Test cases passed | **160 / 160** in 10 suites | [`test_report.md`](results/test_report.md) |
| Requirements (doorstop `SYS`) with all linked tests passing | **40 / 40** | [`trace_matrix.md`](results/trace_matrix.md) |
| Requirement-test links / untraced requirements / orphan tests | 203 / 0 / 0 | `trace_matrix.json` |

| Suite | Passed / total |
|---|---|
| `test_description.py` | 11 / 11 |
| `test_doip.py` | 20 / 20 |
| `test_dtc.py` | 17 / 17 |
| `test_isotp.py` | 16 / 16 |
| `test_j1939.py` | 9 / 9 |
| `test_lin.py` | 17 / 17 |
| `test_results_consistency.py` | 5 / 5 |
| `test_scenarios.py` | 13 / 13 |
| `test_uds_services.py` | 36 / 36 |
| `test_xcp.py` | 16 / 16 |

### Timing measured on the host (simulation, n = 300 requests per row unless noted)

Median / p95 in ms, from [`measurements.json`](results/measurements.json). These are Python processes on one PC over the python-can virtual bus and localhost sockets: they show the behaviour of this simulation, not of a CAN controller or an ECU.

| Path | Request | Median / p95 (ms) |
|---|---|---|
| UDS over ISO-TP (virtual CAN) | TesterPresent 3E 00 (single frame) | 0.18 / 0.26 |
| UDS over ISO-TP (virtual CAN) | ReadDID F190, 20-byte multi-frame response | 0.41 / 0.59 |
| UDS over ISO-TP (virtual CAN) | ReadDID 4003+4004, 69-byte response | 0.66 / 0.92 |
| DoIP -> gateway (local) | TesterPresent to 0x1000 | 0.56 / 1.00 |
| DoIP -> gateway -> CAN | TesterPresent to BMS 0x1001 | 0.98 / 1.45 |
| DoIP -> gateway -> CAN | ReadDID 4003+4004 from BMS | 1.60 / 2.19 |
| DoIP | diagnostic message -> 0x8002 ACK | 0.41 / 0.83 |
| XCP on UDP | SHORT_UPLOAD 4 bytes | 0.17 / 0.35 |

| Measurement | Value |
|---|---|
| 300 ms routine: first NRC 0x78 after / final response after (P2server = 50 ms) | 0.25 ms / 300.5 ms (median, n = 15) |
| ISO-TP 4095-byte transfer, receiver BS 8 / BS 0 | 23.1 ms / 5.1 ms (660 / 587 frames; computed at 500 kbit/s without stuff bits: 146.5 / 130.3 ms) |
| S3server timeout, configured 1.0 s | fell back to default session after 1.0009 s |
| Security-access lockout, configured 1.0 s | seed accepted again after 1.0017 s |
| Gateway lost-communication DTC (P2client 150 ms) | set 150.9 ms after the request to a silent BMS |
| DoIP alive-check takeover (timeout 0.5 s) | new tester activated after 501.2 ms |
| XCP DAQ 10 ms event, 4 signals, 10 s | 1000 DTOs, 100.0 Hz, mean period 10.0 ms, std 0.171 ms, p99 deviation 0.668 ms |
| XCP DAQ 100 ms event, 3 signals | 100 DTOs, 10.0 Hz, mean period 100.0 ms, std 0.189 ms |
| XCP lost DTOs (slave counter gaps) | 0 |
| XCP calibration DOWNLOAD (over-temp limit 150 -> 120 degC, motor at 130 degC) -> DTC testFailed | 48.8 ms |
| Fault injection -> testFailed: cell over-voltage (debounce 3 x 10 ms) | 28.9 ms |
| Fault injection -> testFailed: BMS status frame stopped (50 ms timeout + debounce 10) | 150.2 ms |
| Fault injection -> testFailed: LIN pump silent (5 missed 20 ms polls) | 90.0 ms |
| J1939 DM1 over BAM: sessions / TP.DT gap min-max / errors | 5 / 60.07-60.2 ms / 0 |
| J1939 EEC1 broadcast period | 99.79 ms over 53 frames |
| LIN 4-byte frame at 19200 bit/s: nominal / max (computed) | 4.375 / 6.125 ms in 10 ms slots |
| Scripted DoIP session, CAN frames logged | 27 ([`session.candump.log`](results/session.candump.log), [`session_transcript.md`](results/session_transcript.md)) |

Host: Python 3.12.3, Linux, 12 logical CPUs. Simulation tick overruns during the J1939 run: 0 of 528.

<!-- RESULTS:END -->

The EEC1 period is the mean over the run. EEC1 shares one send queue with the DM1 BAM packets, which go out
60 ms apart, so single gaps vary around the 100 ms period.

## Docs

- [Design notes](docs/DESIGN_NOTES.md): architecture walk-through, the equations the code uses, design choices and where each number comes from.

## Design decisions and trade-offs

- **One description file.** DID layouts, DTC parameters and routines live in YAML, so the
  server, the tester's decoder and the test expectations cannot drift apart. It is ODX-like in
  intent, not an ODX/PDX file.
- **Fault memory modelled on counter-based debouncing** (as in AUTOSAR Dem): consecutive failing
  samples count up, consecutive passing samples count down, a change of direction restarts the count from
  zero, and the status bits move only at the thresholds. Aging and
  healing are evaluated at the end of an operation cycle and only for cycles in which the
  monitor completed (`testNotCompletedThisOperationCycle` clear).
- **Transport-independent UDS server.** The same server object serves ISO-TP, the gateway's
  local path and the in-process transport, so service tests run fast without a bus while the
  end-to-end tests exercise the full DoIP -> CAN path.
- **Response pending is driven by expected duration.** A routine longer than half of P2server
  answers 0x78 immediately and repeats it every 0.8 x P2*server; the gateway resets its wait to
  P2*client on each forwarded 0x78.
- **Gateway lost-communication logic ignores suppressed requests** (0x3E 0x80 and other
  suppressPosRsp requests stay silent by design and must not set a DTC).
- **BAM packets 60 ms apart, not 50 ms.** With the sender sleeping exactly the 50 ms minimum, a
  listener once observed a TP.DT gap just under 50 ms (receive-side scheduling jitter), so the
  nominal gap now has a 10 ms margin inside the 50-200 ms window.
- **XCP memory image instead of variables.** Inverter signals live in a little-endian byte image,
  so UDS DID 0x5010 and XCP DOWNLOAD to 0x2000 change the same calibration value.
- **Own XCP master plus pyxcp.** DAQ timing is measured with the small master in this repo;
  pyxcp 0.31.0 is used as an independent master for CONNECT/GET_STATUS/SHORT_UPLOAD/DOWNLOAD
  to check the slave against a third-party implementation.
- **Short timer values in tests.** S3, security delay and DoIP inactivity are configurable; tests
  use 0.2-1.0 s values so they finish quickly, defaults are S3 = 5 s and delay = 10 s.

## Limitations

- Simulation only. The CAN "bus" is python-can's in-process virtual interface: no bit timing,
  arbitration, error frames, bus-off or bit stuffing. The 500 kbit/s figures above are computed,
  not measured. LIN has no physical layer (break/sync fields, bit errors) and runs on virtual time.
- Timing is host-dependent: Python threads and the OS scheduler set the latencies and jitter
  (the XCP DAQ rows are a scheduler measurement, not a guarantee). CI runs the tests and only a
  smoke run of the timing measurement. Timer tests assert ordering plus wide bounds (for example
  N_Bs 0.2 s accepted as 0.19-1.5 s, DAQ periods checked by DTO count and median gap) so
  they hold on a loaded, shared CI runner.
- UDS covers the services listed above; no 0x23/0x3D memory access, 0x28, 0x2F, 0x34-0x37
  download, authentication (0x29) or periodic DIDs. One security level, with a public demo key.
- DoIP: no TLS (ISO 13400-2:2019 port 3496), no announcement broadcast at start-up, no
  activation line or power-mode handling beyond a fixed "ready" answer.
- XCP: no seed/key, page switching, STIM, programming, or CAN transport; ODT entries are
  byte-granular.
- J1939: concepts only (identifiers, DM1, BAM, one PGN); no address claim, RTS/CTS or DM2/DM3.
  SPNs and DTC numbers in the description are illustrative, not assignments from SAE tables.
- The ECU plant models are deliberately simple (first-order temperature, sinusoidal speed and
  currents); they exist to drive the monitors, not to model a battery or motor accurately.
- No ODX/PDX or A2L file import/export.

## Next steps

- Export an A2L for the inverter memory map and drive pyxcp DAQ from it.
- Add 0x34/0x36/0x37 download and 0x29 authentication to the UDS server.
- Replace the virtual CAN with SocketCAN `vcan` where available and compare the timing.
- Add RTS/CTS and address claim to the J1939 node.

## Licence

MIT, see [LICENSE](LICENSE). Uses python-can (LGPL-3.0), PyYAML (MIT), doorstop (LGPL-3.0),
pyxcp (LGPL-3.0, test-time only), pytest (MIT) and ruff (MIT) as unmodified dependencies.
