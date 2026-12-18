"""LIN 2.x test cases: PID parity, checksums, schedule, sleep/wakeup, node configuration,
and fault propagation from the coolant pump into the BMS fault memory."""

import pytest

from vds import description
from vds.dtc import CDTC, TF
from vds.ecus.bms import Bms
from vds.lin import (
    CoolantPump,
    LinBus,
    LinError,
    LinMaster,
    checksum,
    frame_checksum,
    frame_time,
    parse_pid,
    pid,
)

DESC = description.load()


def make_bms():
    return Bms(DESC.ecus["bms"], DESC.network["doip"]["vin"])


def run(bms, seconds, dt=0.01):
    for _ in range(round(seconds / dt)):
        bms.tick(dt)


@pytest.mark.req("SYS-033")
@pytest.mark.parametrize(
    "frame_id,expected",
    [
        (0x00, 0x80),
        (0x01, 0xC1),
        (0x10, 0x50),
        (0x20, 0x20),
        (0x21, 0x61),
        (0x3C, 0x3C),
        (0x3D, 0x7D),
        (0x3F, 0xBF),
    ],
)
def test_protected_identifier(frame_id, expected):
    """PID parity bits match the LIN 2.x table for representative IDs."""
    assert pid(frame_id) == expected
    assert parse_pid(expected) == frame_id


@pytest.mark.req("SYS-033")
def test_wrong_parity_rejected():
    """A PID with a flipped parity bit is rejected; IDs above 63 are invalid."""
    with pytest.raises(LinError):
        parse_pid(0x21)  # 0x21 needs P0=1 -> 0x61
    with pytest.raises(LinError):
        pid(64)


@pytest.mark.req("SYS-033")
def test_classic_and_enhanced_checksum():
    """Classic checksum over data only for 0x3C; enhanced includes the PID for other frames."""
    data = bytes([0x4A, 0x55, 0x93, 0xE5])
    # carry wrap: 0x4A+0x55=0x9F, +0x93=0x132->0x33, +0xE5=0x118->0x19, ~ -> 0xE6
    assert checksum(data) == 0xE6
    assert frame_checksum(0x3C, data) == 0xE6
    assert frame_checksum(0x21, data) == checksum(data, 0x61)
    assert frame_checksum(0x21, data) != frame_checksum(0x3C, data)
    # receiver property: sum of data + checksum (with carry) == 0xFF
    s = 0x61
    for b in data + bytes([frame_checksum(0x21, data)]):
        s += b
        s = s - 0xFF if s > 0xFF else s
    assert s == 0xFF


@pytest.mark.req("SYS-033", "SYS-034")
def test_frame_time_and_schedule_slots():
    """T_frame_max(8 bytes) at 19.2 kbit/s = 9.04 ms fits the 10 ms schedule slots."""
    nominal, tmax = frame_time(8)
    assert nominal == pytest.approx(124 / 19200)
    assert tmax == pytest.approx(0.0090417, rel=1e-4)
    bms = make_bms()
    assert bms.lin_master.validate_schedule() == []
    bad = LinMaster("m", LinBus(), [(0x20, 0.005)])
    assert len(bad.validate_schedule()) == 1


@pytest.mark.req("SYS-033")
def test_corrupted_checksum_detected_by_subscriber():
    """Corrupting the checksum of the master's 0x20 command sets the pump's response_error bit."""
    bms = make_bms()
    run(bms, 0.1)
    bms.lin.corrupt_checksum.add(CoolantPump.CMD)
    res = bms.lin.transfer(CoolantPump.CMD)
    assert res.status == "checksum_error"
    status = bms.lin.transfer(CoolantPump.STATUS)
    assert status.data[3] & 0x80  # response_error reported once
    assert not bms.lin.transfer(CoolantPump.STATUS).data[3] & 0x80


@pytest.mark.req("SYS-034")
def test_schedule_drives_pump():
    """Hot cells (45 degC) make the master command 4000 rpm; the pump speed DID follows."""
    bms = make_bms()
    for i in range(16):
        bms.set_cell_temperature(i, 45.0)
    run(bms, 2.0)
    assert bms.pump.speed_req == 4000
    assert bms.v["coolant_pump_speed"] > 3900
    ids = [r.frame_id for r in bms.lin.log[:4]]
    assert ids == [0x20, 0x21, 0x20, 0x21]


@pytest.mark.req("SYS-034")
def test_node_configuration_read_by_identifier():
    """0x3C [NAD 06 B2 00 ...] -> 0x3D [NAD 06 F2 supplier function variant]."""
    bms = make_bms()
    bms.lin_master.send_diag(bytes([0x0A, 0x06, 0xB2, 0x00, 0xFF, 0x7F, 0xFF, 0xFF]))
    run(bms, 0.05)
    assert bms.lin_master.diag_response == bytes([0x0A, 0x06, 0xF2, 0xFF, 0x7F, 0x42, 0x00, 0x01])


@pytest.mark.req("SYS-034")
def test_sleep_and_wakeup_without_false_dtc():
    """Go-to-sleep silences the bus for 2 s with no LIN DTC; a pump wakeup resumes polling after 100 ms."""
    bms = make_bms()
    run(bms, 0.1)
    bms.lin_master.goto_sleep()
    run(bms, 0.02)
    assert bms.lin.asleep and not bms.pump.awake
    n = len(bms.lin.log)
    run(bms, 2.0)
    assert len(bms.lin.log) == n
    assert bms.dtc.status("lin_pump_no_response") & TF == 0
    t_wake = bms.lin.t
    bms.pump.request_wakeup(bms.lin)
    run(bms, 0.3)
    first = next(r for r in bms.lin.log[n:])
    assert first.t - t_wake >= 0.1 - 1e-9
    assert all(r.status == "ok" for r in bms.lin.log[n:])


@pytest.mark.req("SYS-035")
def test_pump_no_response_sets_bms_dtc():
    """Silent pump: 5 missed status frames (100 ms of 20 ms polls) -> lin_pump_no_response confirmed."""
    bms = make_bms()
    run(bms, 0.1)
    bms.pump.silent = True
    run(bms, 0.08)
    assert not bms.dtc.status("lin_pump_no_response") & TF
    run(bms, 0.04)
    assert bms.dtc.status("lin_pump_no_response") & CDTC
    bms.pump.silent = False
    run(bms, 0.2)
    assert not bms.dtc.status("lin_pump_no_response") & TF


@pytest.mark.req("SYS-035")
def test_pump_internal_fault_sets_bms_dtc():
    """Pump dry-run flag in two consecutive status frames -> coolant_pump_fault confirmed."""
    bms = make_bms()
    run(bms, 0.1)
    bms.pump.fault_dry_run = True
    run(bms, 0.04)
    assert bms.dtc.status("coolant_pump_fault") & CDTC
    code, snaps = 0x9A0400, bms.dtc.snapshot(0x9A0400, 0x01)
    assert code in bms.dtc.records and 0x4007 in snaps[0x01]
