# Design notes

## What it does

`vehicle-diagnostics-sim` models a small EV diagnostic network in one Python process: a central
gateway, a battery management system (BMS) and a traction inverter, reached by a UDS tester over
DoIP, with ISO-TP on a python-can `virtual` bus behind the gateway, XCP on UDP to the inverter, a
LIN 2.x sub-bus to a coolant pump and a J1939 DM1 broadcaster. Faults are injected into simple
plant models (cell voltages, insulation resistance, motor temperature, phase current, silent CAN
or LIN nodes, corrupted frames, wrong security keys) and test cases check the resulting DTC status
bytes, snapshot and extended data, NRCs and timing. Everything is simulated: there is no physical
bus, controller or vehicle data, and every timing figure is a measurement of this simulation on
the host that ran it.

## How it works

```mermaid
flowchart LR
    YAML[("diag/ecu_description.yaml")] --> DESC["description.py<br/>DID/DTC/routine tables"]
    DESC --> ECUS["ecus/: BMS, inverter, gateway<br/>plant model + monitors"]
    ECUS --> DTC["dtc.py<br/>debounce, status byte,<br/>snapshots, aging"]
    ECUS --> UDS["uds/server.py<br/>ISO 14229-1 services"]
    UDS --> TP["isotp.py<br/>ISO 15765-2 on can_node.py"]
    TP --> GW["gateway_router.py"]
    GW --> DOIP["doip/server.py<br/>ISO 13400-2 entity"]
    DOIP --> TESTER["doip/client.py + uds/client.py<br/>tester"]
    ECUS --> XCP["xcp/slave.py<br/>memory image, DAQ"]
    ECUS --> LIN["lin.py<br/>schedule, pump slave"]
    ECUS --> J["j1939.py<br/>DM1, BAM, EEC1"]
    TESTER --> TESTS["tests/ (pytest, req markers)"]
    TESTS --> REP["tools/report.py, tools/trace_check.py<br/>results/"]
```

Walk-through:

- **Description.** [`diag/ecu_description.yaml`](../diag/ecu_description.yaml) holds DIDs (type,
  scale, offset, access, write security), DTCs (debounce threshold, confirmation, aging, healing,
  snapshot DIDs, J1939 SPN/FMI) and routines. [`src/vds/description.py`](../src/vds/description.py)
  loads it, rejects duplicate DIDs and undefined snapshot DIDs, and provides the DID codecs used by
  servers, testers and tests.
- **ECU models.** [`src/vds/ecus/base.py`](../src/vds/ecus/base.py) keeps the DID values and
  routines; [`bms.py`](../src/vds/ecus/bms.py) and [`inverter.py`](../src/vds/ecus/inverter.py)
  add the plant models and monitors that call `DtcManager.report()` once per tick.
- **Fault memory.** [`src/vds/dtc.py`](../src/vds/dtc.py) turns monitor samples into the ISO 14229-1
  status byte, snapshot records 0x01/0x02 and extended data (occurrence, aging, fault detection
  counter).
- **UDS server.** [`src/vds/uds/server.py`](../src/vds/uds/server.py) implements the services and
  NRCs listed in the README, independent of the transport; [`uds/direct.py`](../src/vds/uds/direct.py)
  is the in-process transport for fast service tests.
- **ISO-TP and CAN.** [`src/vds/isotp.py`](../src/vds/isotp.py) segments messages into SF/FF/CF
  with flow control on top of [`src/vds/can_node.py`](../src/vds/can_node.py), a thread per node
  on the python-can virtual bus with hooks for dropping or corrupting frames.
- **Gateway and DoIP.** [`src/vds/gateway_router.py`](../src/vds/gateway_router.py) forwards
  diagnostic messages from [`src/vds/doip/server.py`](../src/vds/doip/server.py) to the BMS and
  inverter over ISO-TP, forwards NRC 0x78 and sets a lost-communication DTC on silence.
- **XCP.** [`src/vds/xcp/slave.py`](../src/vds/xcp/slave.py) serves the inverter memory image over
  UDP with dynamic DAQ; [`src/vds/xcp/master.py`](../src/vds/xcp/master.py) is the small master used
  for measurement, and pyxcp is used in a test as an independent master.
- **LIN and J1939.** [`src/vds/lin.py`](../src/vds/lin.py) runs the schedule table and the coolant
  pump slave; [`src/vds/j1939.py`](../src/vds/j1939.py) builds identifiers, DM1 and BAM.
- **Network and evidence.** [`src/vds/network.py`](../src/vds/network.py) starts the whole
  network for end-to-end tests. Every test carries `@pytest.mark.req("SYS-xxx")`
  ([`conftest.py`](../conftest.py)); [`tools/report.py`](../tools/report.py) and
  [`tools/trace_check.py`](../tools/trace_check.py) turn a run into the report and trace matrix in
  [`results/`](../results/), and [`tools/measure.py`](../tools/measure.py) writes
  `results/measurements.json`.

## Key equations

**DID scaling** ([`DidDef._raw` / `DidDef._phys`](../src/vds/description.py)):

$$x_{phys} = r \cdot s + o, \qquad r = \operatorname{round}\left(\frac{x_{phys} - o}{s}\right)$$

$r$ is the raw integer on the wire, $s$ the scale and $o$ the offset from the YAML; encoded raw
values are clamped to the range of the DID type (u8, u16, s16, u32).

**Debounce counter and fault detection counter** ([`DtcManager.report`, `DtcRecord.fdc`](../src/vds/dtc.py)):

$$c_{k+1} = \begin{cases} \min(\max(c_k, 0) + 1,\ T) & \text{failed sample} \\ \max(\min(c_k, 0) - 1,\ -T) & \text{passed sample} \end{cases}
\qquad \mathrm{FDC} = \operatorname{clamp}\left(\operatorname{round}\left(\frac{127\, c}{T}\right), -128, 127\right)$$

$T$ is the DTC's debounce threshold. testFailed is set when $c$ reaches $+T$ and cleared at $-T$; a
change of direction restarts the count from zero.

**ISO-TP frame count** ([`IsoTpChannel.send`](../src/vds/isotp.py), checked in
[`tests/test_isotp.py`](../tests/test_isotp.py), used in [`tools/measure.py`](../tools/measure.py)):

$$n_{CF} = \left\lceil \frac{L - 6}{7} \right\rceil, \qquad n_{FC} = 1 + \left\lfloor \frac{n_{CF} - 1}{BS} \right\rfloor \ (BS > 0), \qquad n_{FC} = 1 \ (BS = 0)$$

$L$ is the message length in bytes (8 to 4095), $BS$ the receiver block size. For $L = 4095$ this
gives 660 frames with $BS = 8$ and 587 with $BS = 0$.

**Computed CAN bus time** ([`tools/measure.py`](../tools/measure.py)):

$$t_{bus} = \frac{(n_{FF} + n_{CF} + n_{FC}) \cdot 111\ \text{bit}}{500\,000\ \text{bit/s}}$$

111 bits is a classic frame with an 11-bit identifier, 8 data bytes and interframe space, without
stuff bits. This is a computed reference; the virtual bus has no bit timing.

**Response pending** ([`UdsServer._routine_control`, `UdsServer._run_pending`](../src/vds/uds/server.py)):

$$\text{send 0x78 at once if } t_{routine} \ge 0.5\, P2_{server}, \qquad \text{repeat every } 0.8\, P2^{*}_{server}$$

with $P2_{server} = 50$ ms and $P2^{*}_{server} = 5000$ ms by default.

**LIN protected identifier and frame time** ([`pid`, `frame_time`](../src/vds/lin.py)):

$$P_0 = ID_0 \oplus ID_1 \oplus ID_2 \oplus ID_4, \qquad P_1 = \lnot(ID_1 \oplus ID_3 \oplus ID_4 \oplus ID_5)$$

$$T_{nom} = \frac{34 + 10\,(N + 1)}{f_{baud}}, \qquad T_{max} = 1.4\, T_{nom}$$

$N$ is the number of data bytes and $f_{baud} = 19200$ bit/s; for $N = 4$ this is 4.375 / 6.125 ms.

**J1939 identifier** ([`make_id`](../src/vds/j1939.py)):

$$ID_{29} = (P \ll 26) \,|\, (PGN \ll 8) \,|\, SA$$

$P$ is the priority, $SA$ the source address; for PDU1 PGNs the destination address is placed in
the PS byte of the PGN.

**Inverter motor temperature** ([`Inverter.tick`](../src/vds/ecus/inverter.py)):

$$\vartheta_{k+1} = \vartheta_k + (\vartheta_{target} - \vartheta_k) \cdot \min\left(1, \frac{\Delta t}{30\ \text{s}}\right), \qquad \vartheta_{target} = 40 + 0.15\, i_{pk}$$

A first-order lag towards a current-dependent target, there only to drive the over-temperature
monitor.

## Design choices

- **One YAML description instead of constants in code**, because the server, the tester's decoder
  and the test expectations then read the same DID layouts and DTC parameters and cannot drift
  apart.
- **Counter-based debouncing instead of time-based debouncing**, because it is deterministic per
  tick and matches the common AUTOSAR Dem counter model, so a test can predict the exact sample on
  which testFailed sets.
- **A transport-independent UDS server instead of one bound to ISO-TP**, because the same object
  then serves the in-process transport (fast service tests), ISO-TP and the gateway's local path.
- **The python-can `virtual` interface instead of SocketCAN `vcan`**, because it runs unchanged on
  any OS and CI runner; the cost is no bit timing, arbitration or error frames.
- **A byte-addressed memory image for the inverter instead of named variables**, because UDS DID
  0x5010 and XCP DOWNLOAD to 0x2000 must change the same calibration value.
- **XCP DAQ entries validated against MAX_DTO before they are stored**, so a rejected WRITE_DAQ
  leaves the ODT as it was and a running DAQ list never exceeds the DTO size.
- **BAM TP.DT packets 60 ms apart instead of the 50 ms minimum**, because receive-side scheduling
  jitter on the host once produced a gap just under 50 ms.
- **Wide timer bounds in tests instead of tight ones**, because the tests run on shared CI runners;
  the timing figures come from a separate measurement script, not from test assertions.

## Limits and assumptions

- Simulation only: one process, virtual CAN, localhost sockets, an in-process LIN model. No bus
  physics (bit timing, arbitration, error frames, bus-off, stuff bits, LIN break/sync).
- Timing figures depend on the host, Python threads and the OS scheduler; they are medians and
  p95 over n = 300 requests per path (fewer for the slow rows, as noted in the README) from one
  run, not guarantees.
- UDS covers a subset of ISO 14229-1 (no 0x23/0x3D, 0x28, 0x2F, 0x34-0x37, 0x29, periodic DIDs) and
  one security level with a public demo key.
- DoIP has no TLS, no announcement at start-up and a fixed power-mode answer. XCP has no seed/key,
  page switching, STIM or CAN transport. J1939 has no address claim or RTS/CTS.
- The plant models are deliberately simple (sinusoidal speed and currents, first-order
  temperature) and exist to drive the monitors; SPNs and DTC numbers are illustrative.
- The description is ODX-like YAML; there is no ODX/PDX or A2L import or export.

## Where the numbers come from

| Result | Produced by | Output file |
|---|---|---|
| Test cases passed, per suite | `pytest --vds-results`, [`tools/report.py`](../tools/report.py) | [`results/test_summary.json`](../results/test_summary.json), [`results/test_report.md`](../results/test_report.md) |
| Requirements traced and passing, link count | [`tools/trace_check.py`](../tools/trace_check.py) | [`results/trace_matrix.json`](../results/trace_matrix.json), [`results/trace_matrix.md`](../results/trace_matrix.md) |
| UDS / DoIP / XCP request latency (median, p95) | [`tools/measure.py`](../tools/measure.py) | [`results/measurements.json`](../results/measurements.json) |
| ISO-TP 4095-byte transfer time, frame counts, computed bus time | [`tools/measure.py`](../tools/measure.py) | [`results/measurements.json`](../results/measurements.json) |
| Response-pending, S3, security lockout, alive-check and lost-communication timings | [`tools/measure.py`](../tools/measure.py) | [`results/measurements.json`](../results/measurements.json) |
| Fault injection to testFailed latencies | [`tools/measure.py`](../tools/measure.py) | [`results/measurements.json`](../results/measurements.json) |
| XCP DAQ period statistics and capture | [`tools/measure.py`](../tools/measure.py), [`tools/plot_daq.py`](../tools/plot_daq.py) | [`results/measurements.json`](../results/measurements.json), [`results/xcp_daq.csv`](../results/xcp_daq.csv), [`results/xcp_daq.svg`](../results/xcp_daq.svg) |
| J1939 BAM gaps and EEC1 period | [`tools/measure.py`](../tools/measure.py) | [`results/measurements.json`](../results/measurements.json) |
| Scripted DoIP session, CAN frame count | [`tools/session_log.py`](../tools/session_log.py) | [`results/session.candump.log`](../results/session.candump.log), [`results/session_transcript.md`](../results/session_transcript.md) |

The README results block is rendered from these files by
[`tools/render_readme.py`](../tools/render_readme.py), and
[`tests/test_results_consistency.py`](../tests/test_results_consistency.py) fails if they differ.
All of `results/` is regenerated by [`tools/regenerate_results.sh`](../tools/regenerate_results.sh).
