"""Timing measurements of the simulation on the host it runs on -> results/measurements.json.

All numbers are wall-clock measurements of Python processes on one PC, over the python-can
virtual bus and localhost sockets. They describe this simulation, not any CAN controller,
Ethernet PHY or ECU. Usage:  python tools/measure.py [--quick] [--out results/measurements.json]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vds import description  # noqa: E402
from vds.can_node import CanNode  # noqa: E402
from vds.doip.client import DoipClient, vehicle_identification  # noqa: E402
from vds.dtc import TF  # noqa: E402
from vds.ecus.bms import Bms  # noqa: E402
from vds.ecus.inverter import SIGNALS  # noqa: E402
from vds.isotp import IsoTpChannel, IsoTpParams  # noqa: E402
from vds.j1939 import PGN_DM1, PGN_EEC1, BamReceiver, parse_id  # noqa: E402
from vds.lin import frame_time  # noqa: E402
from vds.network import NetworkConfig, SimNetwork  # noqa: E402
from vds.uds.client import UdsClient  # noqa: E402
from vds.uds.server import UdsServer, UdsTiming  # noqa: E402
from vds.xcp.master import DaqConfig, Signal, XcpMaster  # noqa: E402

DESC = description.load()
CAN_FRAME_BITS = 111  # 11-bit ID, 8 data bytes, incl. 3-bit IFS, no stuff bits


def stats_ms(xs: list[float]) -> dict:
    xs = sorted(xs)
    p = lambda q: xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]  # noqa: E731
    return {
        "n": len(xs),
        "median_ms": round(statistics.median(xs) * 1e3, 3),
        "p95_ms": round(p(0.95) * 1e3, 3),
        "max_ms": round(xs[-1] * 1e3, 3),
        "mean_ms": round(statistics.fmean(xs) * 1e3, 3),
    }


def timed(client: UdsClient, req: bytes, n: int) -> dict:
    out = []
    for _ in range(n):
        out.append(client.request(req).elapsed)
    return stats_ms(out)


# ------------------------------------------------------------- CAN direct
def can_direct(n: int) -> dict:
    ch = f"meas-{uuid.uuid4().hex[:6]}"
    ecu_node, tester_node = CanNode(ch, "bms").start(), CanNode(ch, "tester").start()
    d = DESC.ecus["bms"]
    bms = Bms(d, DESC.network["doip"]["vin"])
    srv = UdsServer(bms, timing=UdsTiming()).start()
    ecu_ch = IsoTpChannel(
        ecu_node, d.response_id, d.request_id, IsoTpParams(block_size=8), on_message=srv.submit
    )
    srv.send = ecu_ch.send
    tch = IsoTpChannel(tester_node, d.request_id, d.response_id, IsoTpParams(block_size=8))
    c = UdsClient(tch, d)
    res = {
        "tester_present_sf": timed(c, b"\x3e\x00", n),
        "read_vin_multiframe": timed(c, b"\x22\xf1\x90", n),
        "read_cells_69B": timed(c, b"\x22\x40\x03\x40\x04", n),
    }
    # ISO-TP bulk transfer 4095 bytes tester -> ECU-side channel (receiver BS 8 and 0)
    sink = IsoTpChannel(ecu_node, 0x7F1, 0x7F0, IsoTpParams(block_size=8))
    src = IsoTpChannel(tester_node, 0x7F0, 0x7F1)
    bulk = {}
    for bs in (8, 0):
        sink.p.block_size = bs
        times = []
        for _ in range(max(3, n // 20)):
            t0 = time.monotonic()
            src.send(bytes(4095))
            assert sink.recv(5.0) is not None
            times.append(time.monotonic() - t0)
        frames = 1 + -(-(4095 - 6) // 7)
        fcs = 1 + ((frames - 2) // bs if bs else 0)
        bulk[f"bs_{bs}"] = {
            **stats_ms(times),
            "can_frames": frames + fcs,
            "computed_500k_bus_ms": round((frames + fcs) * CAN_FRAME_BITS / 500_000 * 1e3, 1),
        }
    res["isotp_4095B"] = bulk
    # response pending
    c.session(0x03)
    pend = [c.routine(0x01, 0x0201) for _ in range(max(5, n // 20))]
    res["routine_0x78"] = {
        "routine_duration_ms": 300,
        "first_0x78": stats_ms([r.first_pending_after for r in pend]),
        "final": stats_ms([r.elapsed for r in pend]),
        "p2_server_ms": 50,
    }
    srv.stop()
    ecu_node.stop()
    tester_node.stop()
    return res


# ----------------------------------------------------------- S3 / lockout
def session_timers() -> dict:
    d = DESC.ecus["bms"]
    bms = Bms(d, DESC.network["doip"]["vin"])
    from vds.uds.direct import DirectTransport

    srv = UdsServer(bms, timing=UdsTiming(s3=1.0, security_delay=1.0))
    c = UdsClient(DirectTransport(srv), d)
    c.session(0x03)
    t0 = srv.last_activity
    while srv.session != 1:
        time.sleep(0.001)
    s3 = srv.events[-1][0] - t0
    c.session(0x03)
    for _ in range(3):
        c.request(b"\x27\x01")
        c.request(b"\x27\x02\x00\x00\x00\x00", check=False)
    t_lock = srv.events[-1][0]
    while c.request(b"\x27\x01", check=False).nrc == 0x37:
        time.sleep(0.002)
    released = time.monotonic() - t_lock
    srv.stop()
    return {
        "s3_configured_s": 1.0,
        "s3_measured_s": round(s3, 4),
        "lockout_configured_s": 1.0,
        "lockout_released_after_s": round(released, 4),
    }


# -------------------------------------------------------------------- DoIP
def doip_path(n: int) -> dict:
    res = {}
    with SimNetwork(NetworkConfig(enable_xcp=False, enable_j1939=False)) as net:
        t0 = time.monotonic()
        assert vehicle_identification("127.0.0.1", net.doip.udp_port) is not None
        res["vehicle_identification_ms"] = round((time.monotonic() - t0) * 1e3, 3)
        c = DoipClient("127.0.0.1", net.doip.tcp_port).connect()
        t0 = time.monotonic()
        assert c.activate() == 0x10
        res["routing_activation_ms"] = round((time.monotonic() - t0) * 1e3, 3)
        bms = UdsClient(c.transport(0x1001), net.desc.ecus["bms"])
        gw = UdsClient(c.transport(0x1000), net.desc.ecus["gateway"])
        res["gateway_local_tester_present"] = timed(gw, b"\x3e\x00", n)
        res["routed_bms_tester_present"] = timed(bms, b"\x3e\x00", n)
        res["routed_bms_read_cells_69B"] = timed(bms, b"\x22\x40\x03\x40\x04", n)
        acks = []
        tp = c.transport(0x1001)
        for _ in range(n):
            tp.send(b"\x3e\x00")
            acks.append(tp.last_ack_s)
            tp.recv(1.0)
        res["diag_ack"] = stats_ms(acks)
        c.close()
        # lost communication detection through the gateway
        c2 = DoipClient("127.0.0.1", net.doip.tcp_port).connect()
        c2.activate()
        net.nodes["bms"].rx_enabled = False
        t0 = time.monotonic()
        c2.transport(0x1001).send(b"\x3e\x00")
        while not net.gateway.dtc.status("lost_comm_bms") & TF:
            time.sleep(0.0005)
        res["gateway_lost_comm_dtc_after_ms"] = round((time.monotonic() - t0) * 1e3, 1)
        res["gateway_p2_client_ms"] = round(net.router.p2 * 1e3)
        res["gateway_lost_comm_status"] = net.gateway.dtc.status("lost_comm_bms")
        c2.close()
    with SimNetwork(
        NetworkConfig(enable_xcp=False, enable_j1939=False, max_sockets=1, alive_check_timeout=0.5)
    ) as net:
        dead = DoipClient("127.0.0.1", net.doip.tcp_port, answer_alive_check=False).connect()
        dead.activate()
        new = DoipClient("127.0.0.1", net.doip.tcp_port, sa=0x0E81).connect()
        t0 = time.monotonic()
        code = new.activate()
        res["alive_check_takeover"] = {
            "code": code,
            "alive_check_timeout_s": 0.5,
            "activation_ms": round((time.monotonic() - t0) * 1e3, 1),
        }
        dead.close()
        new.close()
    return res


# --------------------------------------------------------------------- XCP
def xcp(seconds: float, n: int, csv_path: Path | None = None) -> dict:
    with SimNetwork(NetworkConfig(enable_j1939=False)) as net:
        m = XcpMaster("127.0.0.1", net.xcp.port)
        m.connect()
        sig = lambda k: Signal(k, *SIGNALS[k])  # noqa: E731
        rt = []
        for _ in range(n):
            t0 = time.monotonic()
            m.short_upload(0x1000, 4)
            rt.append(time.monotonic() - t0)
        # calibration download -> DTC reaction
        net.inverter.force_motor_temp = 130.0
        time.sleep(0.2)
        m.write(sig("cal_overtemp_limit"), 120.0)
        t0 = time.monotonic()
        while not net.inverter.dtc.status("motor_overtemperature") & TF:
            time.sleep(0.001)
        cal_to_dtc = time.monotonic() - t0
        net.inverter.force_motor_temp = None
        fast = DaqConfig(
            0, [sig("phase_current_u"), sig("phase_current_v"), sig("phase_current_w"), sig("motor_speed")]
        )
        slow = DaqConfig(1, [sig("motor_temperature"), sig("dc_link_voltage"), sig("tick_counter")])
        m.setup_daq([fast, slow])
        m.start_daq()
        time.sleep(seconds)
        m.stop_daq()
        time.sleep(0.05)
        if csv_path is not None:
            t0 = fast.samples[0].slave_ts_us
            rows = ["t_s,phase_current_u_A,phase_current_v_A,phase_current_w_A,motor_speed_rpm"]
            for smp in fast.samples:
                if (smp.slave_ts_us - t0) / 1e6 > 4.0:
                    break
                v = smp.values
                rows.append(
                    f"{(smp.slave_ts_us - t0) / 1e6:.6f},{v['phase_current_u']:.3f},"
                    f"{v['phase_current_v']:.3f},{v['phase_current_w']:.3f},{v['motor_speed']:.1f}"
                )
            csv_path.write_text("\n".join(rows) + "\n")
        out = {
            "short_upload_round_trip": stats_ms(rt),
            "calibration_to_dtc_ms": round(cal_to_dtc * 1e3, 1),
            "daq_duration_s": seconds,
            "slave_ctr_gaps": m.slave_ctr_gaps,
            "unknown_dto": m.unknown_dto,
        }
        for name, cfg, nominal in (("event_10ms", fast, 0.010), ("event_100ms", slow, 0.100)):
            ts = [s.slave_ts_us / 1e6 for s in cfg.samples]
            host = [s.host_time for s in cfg.samples]
            per = [b - a for a, b in zip(ts, ts[1:], strict=False)]
            hper = [b - a for a, b in zip(host, host[1:], strict=False)]
            out[name] = {
                "samples": len(ts),
                "signals": len(cfg.signals),
                "rate_hz": round((len(ts) - 1) / (ts[-1] - ts[0]), 3),
                "mean_period_ms": round(statistics.fmean(per) * 1e3, 3),
                "period_std_ms": round(statistics.pstdev(per) * 1e3, 3),
                "period_p99_dev_ms": round(
                    sorted(abs(p - nominal) for p in per)[int(0.99 * (len(per) - 1))] * 1e3, 3
                ),
                "max_period_ms": round(max(per) * 1e3, 3),
                "host_receive_period_std_ms": round(statistics.pstdev(hper) * 1e3, 3),
            }
        m.close()
    return out


# ------------------------------------------------------------- J1939 + sim
def j1939_and_sim(seconds: float) -> dict:
    with SimNetwork() as net:
        listener = CanNode(net.j1939_channel, "meas-j1939")
        frames = []
        listener.add_any_handler(
            lambda msg: frames.append((time.monotonic(), msg.arbitration_id, bytes(msg.data)))
        )
        listener.start()
        # DTC latency: injection -> testFailed in the running simulation (10 ms tick)
        lat = {}
        t0 = time.monotonic()
        net.bms.set_cell_voltage(3, 4.4)
        while not net.bms.dtc.status("cell_overvoltage") & TF:
            time.sleep(0.0005)
        lat["cell_overvoltage_debounce3_ms"] = round((time.monotonic() - t0) * 1e3, 1)
        t0 = time.monotonic()
        net.bms.can_tx_enabled = False
        while not net.inverter.dtc.status("lost_comm_bms") & TF:
            time.sleep(0.0005)
        lat["inverter_bms_timeout_ms"] = round((time.monotonic() - t0) * 1e3, 1)
        net.bms.can_tx_enabled = True
        t0 = time.monotonic()
        net.bms.pump.silent = True
        while not net.bms.dtc.status("lin_pump_no_response") & TF:
            time.sleep(0.0005)
        lat["lin_pump_no_response_ms"] = round((time.monotonic() - t0) * 1e3, 1)
        net.bms.pump.silent = False
        net.inverter.force_motor_temp = 180.0
        net.inverter.force_phase_current = 900.0
        time.sleep(seconds)
        listener.stop()
        lateness = sorted(net.tick_lateness)
        sim = {
            "ticks": net.ticks,
            "overruns": net.overruns,
            "tick_lateness_p99_ms": round(lateness[int(0.99 * (len(lateness) - 1))] * 1e3, 3),
        }
    rx = BamReceiver()
    for t, cid, data in frames:
        rx.feed(cid, data, t)
    gaps = [b - a for *_x, times in rx.completed for a, b in zip(times, times[1:], strict=False)]
    eec1 = [t for t, cid, _ in frames if parse_id(cid)[1] == PGN_EEC1]
    dm1_bam = [c for c in rx.completed if c[1] == PGN_DM1]
    return {
        "dtc_latency": lat,
        "sim": sim,
        "j1939": {
            "dm1_bam_sessions": len(dm1_bam),
            "bam_gap_min_ms": round(min(gaps) * 1e3, 2),
            "bam_gap_max_ms": round(max(gaps) * 1e3, 2),
            "bam_errors": len(rx.errors),
            "eec1_frames": len(eec1),
            "eec1_mean_period_ms": round((eec1[-1] - eec1[0]) / (len(eec1) - 1) * 1e3, 2),
        },
    }


def lin_timing() -> dict:
    nominal, tmax = frame_time(4)
    n8, m8 = frame_time(8)
    return {
        "baud": 19200,
        "status_frame_4B_nominal_ms": round(nominal * 1e3, 3),
        "status_frame_4B_max_ms": round(tmax * 1e3, 3),
        "frame_8B_max_ms": round(m8 * 1e3, 3),
        "slot_ms": 10.0,
        "schedule_cycle_ms": 20.0,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="fewer samples (CI smoke run)")
    ap.add_argument("--out", default=str(ROOT / "results" / "measurements.json"))
    a = ap.parse_args()
    n = 30 if a.quick else 300
    secs = 2.0 if a.quick else 10.0
    t_start = time.time()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    out = {
        "host": {
            "python": platform.python_version(),
            "system": platform.system(),
            "cpus": os.cpu_count(),
            "bus": "python-can virtual interface + localhost sockets",
        },
        "samples_per_uds_measurement": n,
        "uds_can_direct": can_direct(n),
        "uds_timers": session_timers(),
        "doip": doip_path(n),
        "xcp": xcp(secs, n, Path(a.out).parent / "xcp_daq.csv"),
        "lin": lin_timing(),
        **j1939_and_sim(3.0 if a.quick else 5.0),
    }
    out["wall_time_s"] = round(time.time() - t_start, 1)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
