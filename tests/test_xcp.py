"""XCP on Ethernet (UDP) test cases: connection, upload, calibration download, DAQ,
plus an interoperability check with the open-source pyxcp master."""

import struct
import time

import pytest

from vds import description
from vds.dtc import TF
from vds.ecus.inverter import SIGNALS, Inverter
from vds.xcp import constants as X
from vds.xcp.master import DaqConfig, Signal, XcpError, XcpMaster
from vds.xcp.slave import XcpSlave

DESC = description.load()


def sig(name):
    addr, fmt = SIGNALS[name]
    return Signal(name, addr, fmt)


@pytest.fixture
def rig():
    inv = Inverter(DESC.ecus["inverter"], DESC.network["doip"]["vin"])
    slave = XcpSlave(inv).start()
    master = XcpMaster("127.0.0.1", slave.port)
    yield inv, slave, master
    master.close()
    slave.stop()


@pytest.mark.req("SYS-029")
def test_connect_and_status(rig):
    """CONNECT returns CAL/PAG + DAQ resources, Intel byte order, MAX_CTO 255 / MAX_DTO 1024."""
    _, _, m = rig
    info = m.connect()
    assert info["resource"] == X.RES_CAL_PAG | X.RES_DAQ
    assert info["comm_mode_basic"] == 0x00
    assert (info["max_cto"], info["max_dto"]) == (255, 1024)
    assert m.get_status() == {"session_status": 0, "resource_protection": 0}
    assert m.synch() == X.ERR_CMD_SYNCH


@pytest.mark.req("SYS-029")
def test_disconnected_slave_ignores_commands(rig):
    """Before CONNECT (and after DISCONNECT) the slave does not answer other commands."""
    _, _, m = rig
    m.timeout = 0.2
    with pytest.raises(TimeoutError):
        m.get_status()
    m.connect()
    m.disconnect()
    with pytest.raises(TimeoutError):
        m.get_status()


@pytest.mark.req("SYS-029")
def test_unknown_command(rig):
    """An unimplemented command (0xD2 PROGRAM_START) -> ERR_CMD_UNKNOWN."""
    _, _, m = rig
    m.connect()
    with pytest.raises(XcpError) as e:
        m.command(0xD2)
    assert e.value.code == X.ERR_CMD_UNKNOWN


@pytest.mark.req("SYS-030")
def test_short_upload_and_upload_measurements(rig):
    """SHORT_UPLOAD and SET_MTA+UPLOAD read the live memory image."""
    inv, _, m = rig
    m.connect()
    inv.set("motor_temperature", 77.25)
    assert m.read(sig("motor_temperature")) == 77.25
    m.set_mta(0x1000)
    block = m.upload(0x1C)
    assert struct.unpack_from("<f", block, 0x10)[0] == pytest.approx(355.2, abs=1e-4)
    assert len(m.upload(600)) == 600  # spans several UPLOAD commands


@pytest.mark.req("SYS-030")
def test_upload_out_of_range(rig):
    """Addresses outside 0x1000..0x2FFF -> ERR_OUT_OF_RANGE."""
    _, _, m = rig
    m.connect()
    for addr in (0x0FFC, 0x2FFE, 0x8000):
        with pytest.raises(XcpError) as e:
            m.short_upload(addr, 4)
        assert e.value.code == X.ERR_OUT_OF_RANGE


@pytest.mark.req("SYS-031", "SYS-037")
def test_calibration_changes_dtc_threshold(rig):
    """Motor at 130 degC passes with limit 150; after DOWNLOAD of 120.0 the over-temp DTC sets."""
    inv, _, m = rig
    m.connect()
    inv.force_motor_temp = 130.0
    for _ in range(10):
        inv.tick(0.01)
    assert not inv.dtc.status("motor_overtemperature") & TF
    m.write(sig("cal_overtemp_limit"), 120.0)
    assert m.read(sig("cal_overtemp_limit")) == 120.0
    assert inv.v["overtemp_limit"] == 120.0  # same bytes seen by UDS DID 0x5010
    for _ in range(5):
        inv.tick(0.01)
    assert inv.dtc.status("motor_overtemperature") & TF


@pytest.mark.req("SYS-031")
def test_download_outside_calibration_is_write_protected(rig):
    """DOWNLOAD into measurement RAM (0x1000) -> ERR_WRITE_PROTECTED; memory unchanged."""
    inv, _, m = rig
    m.connect()
    before = inv.read_mem(0x1000, 4)
    m.set_mta(0x1000)
    with pytest.raises(XcpError) as e:
        m.download(b"\x00\x00\x00\x00")
    assert e.value.code == X.ERR_WRITE_PROTECTED
    assert inv.read_mem(0x1000, 4) == before


@pytest.mark.req("SYS-032")
def test_daq_sequence_errors(rig):
    """ALLOC_ODT before ALLOC_DAQ -> ERR_SEQUENCE; WRITE_DAQ outside memory -> ERR_OUT_OF_RANGE."""
    _, _, m = rig
    m.connect()
    m.command(X.FREE_DAQ)
    with pytest.raises(XcpError) as e:
        m.command(X.ALLOC_ODT, 0, b"\x00\x00", 1)
    assert e.value.code == X.ERR_SEQUENCE
    m.command(X.ALLOC_DAQ, 0, b"\x01\x00")
    m.command(X.ALLOC_ODT, 0, b"\x00\x00", 1)
    m.command(X.ALLOC_ODT_ENTRY, 0, b"\x00\x00", 0, 1)
    m.command(X.SET_DAQ_PTR, 0, b"\x00\x00", 0, 0)
    with pytest.raises(XcpError) as e:
        m.command(X.WRITE_DAQ, 0xFF, 4, 0, (0x9000).to_bytes(4, "little"))
    assert e.value.code == X.ERR_OUT_OF_RANGE


@pytest.mark.req("SYS-032")
def test_daq_processor_and_event_info(rig):
    """Dynamic DAQ, timestamps supported, 2 event channels (10 ms, 100 ms)."""
    _, _, m = rig
    m.connect()
    info = m.command(X.GET_DAQ_PROCESSOR_INFO)
    assert info[0] & 0x01 and info[0] & 0x10 and int.from_bytes(info[3:5], "little") == 2
    assert m.command(X.GET_DAQ_EVENT_INFO, 0, b"\x00\x00")[3] == 10
    assert m.command(X.GET_DAQ_EVENT_INFO, 0, b"\x01\x00")[3] == 100


@pytest.mark.req("SYS-032")
def test_daq_rates(rig):
    """10 ms and 100 ms DAQ lists for 2 s: median period within 10 % of nominal, no lost packets."""
    inv, slave, m = rig
    m.connect()
    fast = DaqConfig(0, [sig("phase_current_u"), sig("phase_current_v"), sig("motor_speed")])
    slow = DaqConfig(1, [sig("motor_temperature"), sig("dc_link_voltage")])
    m.setup_daq([fast, slow])
    m.start_daq()
    assert m.get_status()["session_status"] & X.SS_DAQ_RUNNING
    t_end = time.monotonic() + 2.0
    while time.monotonic() < t_end:
        inv.tick(0.01)
        time.sleep(0.01)
    m.stop_daq()
    time.sleep(0.2)
    for i, cfg in enumerate((fast, slow)):
        assert len(cfg.samples) == slave.daq[i].counter  # one DTO per fired event, none dropped
    for cfg, nominal in ((fast, 0.010), (slow, 0.100)):
        ts = [s.slave_ts_us for s in cfg.samples]
        periods = sorted((b - a) / 1e6 for a, b in zip(ts, ts[1:], strict=False))
        median = periods[len(periods) // 2]
        mean = sum(periods) / len(periods)
        assert abs(median - nominal) / nominal < 0.10, (nominal, median)
        # the slave skips events it overran, so on a loaded host the mean can drift: wide bound
        assert abs(mean - nominal) / nominal < 0.25, (nominal, mean)
    assert len(fast.samples) >= 180 and len(slow.samples) >= 18
    assert m.unknown_dto == 0 and m.slave_ctr_gaps == 0
    assert {s.pid for s in fast.samples} == {0} and {s.pid for s in slow.samples} == {1}


@pytest.mark.req("SYS-032")
def test_daq_prescaler(rig):
    """Prescaler 5 on the 10 ms event: one DTO per 5 events, median period 50 ms."""
    _, slave, m = rig
    m.connect()
    cfg = DaqConfig(0, [sig("tick_counter")], prescaler=5)
    m.setup_daq([cfg])
    m.start_daq()
    time.sleep(2.0)
    m.stop_daq()
    time.sleep(0.2)
    assert len(cfg.samples) == slave.daq[0].counter // 5
    ts = [s.slave_ts_us for s in cfg.samples]
    gaps = sorted((b - a) / 1e6 for a, b in zip(ts, ts[1:], strict=False))
    # median, not mean: a skipped event on a loaded host stretches single gaps, not the prescaler
    assert abs(gaps[len(gaps) // 2] - 0.050) / 0.050 < 0.10


@pytest.mark.req("SYS-032")
def test_first_pid_counts_odts_of_previous_lists(rig):
    """With 2 ODTs in DAQ list 0, list 1 starts at absolute ODT number (PID) 2."""
    _, slave, _ = rig
    with slave.lock:
        h = slave.handle
        h(bytes([X.CONNECT, 0x00]))
        h(bytes([X.FREE_DAQ]))
        h(bytes([X.ALLOC_DAQ, 0x00, 2, 0]))
        h(bytes([X.ALLOC_ODT, 0x00, 0, 0, 2]))
        h(bytes([X.ALLOC_ODT, 0x00, 1, 0, 1]))
        assert h(bytes([X.START_STOP_DAQ_LIST, 0x02, 0, 0])) == bytes([X.PID_RES, 0])
        assert h(bytes([X.START_STOP_DAQ_LIST, 0x02, 1, 0])) == bytes([X.PID_RES, 2])
        h(bytes([X.DISCONNECT]))


@pytest.mark.req("SYS-029", "SYS-030", "SYS-031")
def test_pyxcp_master_interoperability(rig):
    """The open-source pyxcp master connects, reads status, SHORT_UPLOADs and DOWNLOADs a calibration."""
    pyxcp = pytest.importorskip("pyxcp")
    from pyxcp.config import create_application_from_config, set_application

    inv, slave, _ = rig
    app = create_application_from_config(
        {"Transport": {"Eth": {"host": "127.0.0.1", "port": slave.port, "protocol": "UDP", "ipv6": False}}}
    )
    set_application(app)
    with pyxcp.Master("eth", app) as x:
        r = x.connect()
        assert r.maxCto == 255 and r.maxDto == 1024 and r.resource.daq
        assert not x.getStatus().sessionStatus.daqRunning
        assert struct.unpack("<f", x.shortUpload(4, 0x2000))[0] == 150.0
        x.setMta(0x2004)
        x.download(struct.pack("<f", 550.0))
        x.disconnect()
    assert inv.get("cal_overcurrent_limit") == 550.0


def xcp_err(m, *payload):
    with pytest.raises(XcpError) as e:
        m.command(*payload)
    return e.value.code


@pytest.mark.req("SYS-030", "SYS-031")
def test_transfer_size_and_syntax_errors(rig):
    """UPLOAD / SHORT_UPLOAD above MAX_CTO-1 -> OUT_OF_RANGE; short DOWNLOAD or truncated UPLOAD -> CMD_SYNTAX."""
    inv, _, m = rig
    m.connect()
    m.set_mta(0x1000)
    assert xcp_err(m, X.UPLOAD, 255) == X.ERR_OUT_OF_RANGE
    assert xcp_err(m, X.SHORT_UPLOAD, 255, 0, 0, (0x1000).to_bytes(4, "little")) == X.ERR_OUT_OF_RANGE
    assert len(m.command(X.UPLOAD, 254)) == 254
    assert xcp_err(m, X.UPLOAD) == X.ERR_CMD_SYNTAX
    before = inv.read_mem(0x2000, 4)
    m.set_mta(0x2000)
    assert xcp_err(m, X.DOWNLOAD, 4, b"\x00\x00") == X.ERR_CMD_SYNTAX
    assert inv.read_mem(0x2000, 4) == before


@pytest.mark.req("SYS-032")
def test_daq_configuration_errors(rig):
    """Dynamic DAQ rejects out-of-order, out-of-range and oversized configuration steps."""
    _, slave, m = rig
    m.connect()
    assert (
        xcp_err(m, X.WRITE_DAQ, 0xFF, 4, 0, (0x1000).to_bytes(4, "little")) == X.ERR_SEQUENCE
    )  # no SET_DAQ_PTR
    m.command(X.FREE_DAQ)
    m.command(X.ALLOC_DAQ, 0, b"\x01\x00")
    assert xcp_err(m, X.ALLOC_DAQ, 0, b"\x01\x00") == X.ERR_SEQUENCE
    assert xcp_err(m, X.ALLOC_ODT, 0, b"\x01\x00", 1) == X.ERR_OUT_OF_RANGE  # list 1 does not exist
    m.command(X.ALLOC_ODT, 0, b"\x00\x00", 1)
    assert xcp_err(m, X.ALLOC_ODT_ENTRY, 0, b"\x00\x00", 1, 4) == X.ERR_OUT_OF_RANGE  # ODT 1 does not exist
    m.command(X.ALLOC_ODT_ENTRY, 0, b"\x00\x00", 0, 5)
    assert xcp_err(m, X.SET_DAQ_PTR, 0, b"\x00\x00", 0, 5) == X.ERR_OUT_OF_RANGE
    m.command(X.SET_DAQ_PTR, 0, b"\x00\x00", 0, 0)
    for addr in (0x1000, 0x1100, 0x1200):
        m.command(X.WRITE_DAQ, 0xFF, 255, 0, addr.to_bytes(4, "little"))
    # PID + 4-byte timestamp + 4 x 255 bytes = 1025 > MAX_DTO (1024)
    assert xcp_err(m, X.WRITE_DAQ, 0xFF, 255, 0, (0x1300).to_bytes(4, "little")) == X.ERR_DAQ_CONFIG
    assert slave.daq[0].odts[0][3] == (0, 0)  # the rejected entry is not kept
    m.command(X.WRITE_DAQ, 0xFF, 254, 0, (0x1300).to_bytes(4, "little"))  # exactly 1024 fits
    m.command(X.WRITE_DAQ, 0xFF, 0, 0, (0x1400).to_bytes(4, "little"))
    assert xcp_err(m, X.WRITE_DAQ, 0xFF, 1, 0, (0x1400).to_bytes(4, "little")) == X.ERR_OUT_OF_RANGE
    assert xcp_err(m, X.SET_DAQ_LIST_MODE, 0x10, b"\x00\x00", b"\x02\x00", 1, 0) == X.ERR_OUT_OF_RANGE
    assert xcp_err(m, X.START_STOP_DAQ_LIST, 3, b"\x00\x00") == X.ERR_MODE_NOT_VALID
    assert xcp_err(m, X.GET_DAQ_EVENT_INFO, 0, b"\x02\x00") == X.ERR_OUT_OF_RANGE
    assert not slave.daq[0].running


@pytest.mark.req("SYS-032")
def test_daq_resolution_and_clock(rig):
    """Resolution info reports a 4-byte, 1 us timestamp; GET_DAQ_CLOCK advances with host time."""
    _, _, m = rig
    m.connect()
    assert m.command(X.GET_DAQ_RESOLUTION_INFO)[4] == 0x34
    t1 = int.from_bytes(m.command(X.GET_DAQ_CLOCK)[3:7], "little")
    time.sleep(0.05)
    t2 = int.from_bytes(m.command(X.GET_DAQ_CLOCK)[3:7], "little")
    assert 40_000 <= (t2 - t1) & 0xFFFFFFFF < 1_000_000
