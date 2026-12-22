"""UDS service test cases (ISO 14229-1) against the BMS and inverter servers, in-process.

Short S3 / security-delay values are used so the timeout behaviour can be measured
inside a test run; the default values are S3 = 5 s, delay = 10 s.
"""

import time

import pytest

from vds import description
from vds.dtc import CDTC, PDTC, TF
from vds.ecus.bms import Bms
from vds.ecus.inverter import Inverter
from vds.uds.client import NegativeResponseError, UdsClient
from vds.uds.constants import demo_key
from vds.uds.direct import DirectTransport
from vds.uds.server import UdsServer, UdsTiming

DESC = description.load()
VIN = DESC.network["doip"]["vin"]


def make(kind="bms", **timing):
    defn = DESC.ecus[kind]
    ecu = (Bms if kind == "bms" else Inverter)(defn, VIN)
    t = UdsTiming(**({"s3": 0.3, "security_delay": 0.3} | timing))
    server = UdsServer(ecu, timing=t)
    tp = DirectTransport(server)
    client = UdsClient(tp, defn)
    return ecu, server, client


@pytest.fixture
def bms():
    ecu, server, client = make("bms")
    yield ecu, server, client
    server.stop()


@pytest.fixture
def inv():
    ecu, server, client = make("inverter")
    yield ecu, server, client
    server.stop()


def nrc(client, req):
    with pytest.raises(NegativeResponseError) as e:
        client.request(bytes(req))
    return e.value.nrc


# ------------------------------------------------------------------ 0x10 / S3
@pytest.mark.req("SYS-009")
def test_session_control_timing_parameters(bms):
    """0x10 0x03 -> 50 03 00 32 01 F4 (P2 = 50 ms, P2* = 5000 ms in 10 ms units)."""
    _, server, c = bms
    server.t.s3 = 5.0
    assert c.session(0x03).data == bytes.fromhex("5003003201f4")
    assert c.read_did(0xF186) == 3
    assert c.session(0x01).data[:2] == b"\x50\x01"


@pytest.mark.req("SYS-009")
def test_programming_session_only_from_extended(bms):
    """Default -> programming is refused with 0x7E; extended -> programming is accepted."""
    _, _, c = bms
    assert nrc(c, [0x10, 0x02]) == 0x7E
    c.session(0x03)
    assert c.session(0x02).data[:2] == b"\x50\x02"


@pytest.mark.req("SYS-009", "SYS-019")
def test_session_control_bad_subfunction_and_length(bms):
    """Unknown session 0x05 -> 0x12, extra byte -> 0x13."""
    _, _, c = bms
    assert nrc(c, [0x10, 0x05]) == 0x12
    assert nrc(c, [0x10, 0x03, 0x00]) == 0x13


@pytest.mark.req("SYS-010")
def test_s3_timeout_returns_to_default_and_relocks(bms):
    """With S3 = 0.3 s and no traffic the session falls back to default and security re-locks."""
    _, server, c = bms
    c.session(0x03)
    c.unlock()
    assert server.unlocked == 1
    time.sleep(0.45)
    assert server.session == 1 and server.unlocked == 0
    assert server.stats.s3_timeouts == 1
    assert c.read_did(0xF186) == 1


@pytest.mark.req("SYS-010", "SYS-018")
def test_tester_present_keeps_session_alive(bms):
    """TesterPresent (suppressed) every 0.05 s keeps the extended session for 0.8 s > S3 (0.3 s)."""
    _, server, c = bms
    c.session(0x03)
    for _ in range(16):
        c.tester_present(suppress=True)
        time.sleep(0.05)
    assert server.session == 3


# -------------------------------------------------------------------- 0x27
@pytest.mark.req("SYS-011")
def test_security_unlock_with_demo_key(bms):
    """requestSeed -> 4-byte seed; sendKey(demo_key) -> 67 02; second requestSeed -> zero seed."""
    _, server, c = bms
    c.session(0x03)
    seed = c.request(b"\x27\x01").data[2:]
    assert len(seed) == 4 and seed != b"\0\0\0\0"
    assert c.request(b"\x27\x02" + demo_key(seed, 1)).data == b"\x67\x02"
    assert c.request(b"\x27\x01").data == b"\x67\x01\x00\x00\x00\x00"


@pytest.mark.req("SYS-011")
def test_security_invalid_key_attempts_and_delay(bms):
    """Wrong key -> 0x35, 0x35, then 0x36; requestSeed during delay -> 0x37; after delay OK."""
    _, server, c = bms
    server.t.s3 = 5.0
    c.session(0x03)
    codes = []
    for _ in range(3):
        c.request(b"\x27\x01")
        codes.append(nrc(c, b"\x27\x02\xde\xad\xbe\xef"))
    assert codes == [0x35, 0x35, 0x36]
    assert nrc(c, b"\x27\x01") == 0x37
    time.sleep(0.35)
    c.unlock()
    assert server.unlocked == 1


@pytest.mark.req("SYS-011")
def test_security_sequence_and_session_errors(bms):
    """sendKey without seed -> 0x24; 0x27 in default session -> 0x7F; level 0x03 -> 0x12."""
    _, _, c = bms
    assert nrc(c, b"\x27\x01") == 0x7F
    c.session(0x03)
    assert nrc(c, b"\x27\x02\x00\x00\x00\x00") == 0x24
    assert nrc(c, b"\x27\x03") == 0x12
    assert nrc(c, b"\x27\x01\x00") == 0x13


@pytest.mark.req("SYS-011", "SYS-009")
def test_session_change_relocks_security(bms):
    """Changing session locks security again."""
    _, server, c = bms
    c.session(0x03)
    c.unlock()
    c.session(0x03)
    assert server.unlocked == 0


# -------------------------------------------------------------------- 0x22
@pytest.mark.req("SYS-012")
def test_read_identification_dids(bms):
    """VIN, serial and software version decode to the configured strings."""
    _, _, c = bms
    assert c.read_did(0xF190) == VIN
    assert c.read_did(0xF18C) == "SN10010001"
    assert c.read_did(0xF195) == "1.4.2"


@pytest.mark.req("SYS-012", "SYS-022")
def test_read_multiple_dids_multi_frame(bms):
    """One 0x22 request for 3 DIDs returns 2+32+2+32+2+2 bytes in one response."""
    _, _, c = bms
    out = c.read_dids(0x4003, 0x4004, 0x4002)
    assert len(out[0x4003]) == 32 and len(out[0x4004]) == 32
    assert DESC.ecus["bms"].dids[0x4003].decode(out[0x4003]) == [3.7] * 16


@pytest.mark.req("SYS-012")
def test_read_did_errors(bms):
    """Unknown DID -> 0x31; odd length -> 0x13; unknown DIDs are skipped if one is known."""
    _, _, c = bms
    assert nrc(c, b"\x22\xab\xcd") == 0x31
    assert nrc(c, b"\x22\xf1") == 0x13
    data = c.request(b"\x22\xab\xcd\xf1\x95").data
    assert data[:3] == b"\x62\xf1\x95"


# -------------------------------------------------------------------- 0x2E
@pytest.mark.req("SYS-013")
def test_write_did_preconditions(bms):
    """Default session -> 0x7F; extended but locked -> 0x33; read-only -> 0x31; bad length -> 0x13."""
    _, _, c = bms
    assert nrc(c, b"\x2e\x40\x10\x10\x68") == 0x7F
    c.session(0x03)
    assert nrc(c, b"\x2e\x40\x10\x10\x68") == 0x33
    assert nrc(c, b"\x2e\x40\x10\x10") == 0x33  # security is checked before the total length
    c.unlock()
    assert nrc(c, b"\x2e\x40\x01\x00\x00") == 0x31
    assert nrc(c, b"\x2e\x40\x10\x10") == 0x13
    assert nrc(c, b"\x2e\x40\x10\x27\x10") == 0x31  # 10.0 V rejected by the range check


@pytest.mark.req("SYS-013", "SYS-036")
def test_write_limit_changes_monitor(bms):
    """Lowering the OV limit to 3.65 V makes healthy 3.70 V cells fail the over-voltage monitor."""
    ecu, _, c = bms
    c.session(0x03)
    c.unlock()
    c.write_did(0x4010, 3.65)
    assert c.read_did(0x4010) == 3.65
    for _ in range(3):
        ecu.tick(0.01)
    assert ecu.dtc.status("cell_overvoltage") & TF


# -------------------------------------------------------------------- 0x19
@pytest.mark.req("SYS-014")
def test_read_dtc_count_and_list(bms):
    """After an injected over-temperature: count(0x08)=1 and list(0x09) contains 9A024B status 0x2F|WIR."""
    ecu, _, c = bms
    assert c.dtc_count(0x09) == 0
    ecu.set_cell_temperature(5, 70.0)
    for _ in range(5):
        ecu.tick(0.01)
    resp = c.request(b"\x19\x01\x08").data
    assert resp == bytes([0x59, 0x01, 0xFF, 0x01, 0x00, 0x01])
    assert c.dtcs(0x09) == {0x9A024B: 0xAF}


@pytest.mark.req("SYS-015", "SYS-006")
def test_read_snapshot_record(bms):
    """0x19 0x04 returns record 0x01 with the 3 snapshot DIDs captured at failure time."""
    ecu, _, c = bms
    ecu.set_cell_temperature(5, 70.0)
    for _ in range(5):
        ecu.tick(0.01)
    status, recs = c.snapshot(0x9A024B, 0xFF)
    assert status & CDTC
    assert set(recs) == {0x01, 0x02}
    bms_def = DESC.ecus["bms"]
    assert bms_def.dids[0x4006].decode(recs[0x01][0x4006]) == 70.0
    assert bms_def.dids[0x4001].decode(recs[0x01][0x4001]) == pytest.approx(355.2)


@pytest.mark.req("SYS-015", "SYS-007")
def test_read_extended_data(bms):
    """0x19 0x06 0xFF returns occurrence 1, aging 0, FDC 127."""
    ecu, _, c = bms
    ecu.set_insulation(100)
    for _ in range(3):
        ecu.tick(0.01)
    status, ext = c.extended_data(0x9A0311)
    assert status & PDTC
    assert ext == {0x01: 1, 0x02: 0, 0x03: 127}


@pytest.mark.req("SYS-015")
def test_read_dtc_info_errors(bms):
    """Unknown DTC / record -> 0x31; unsupported sub-function -> 0x12; bad length -> 0x13."""
    _, _, c = bms
    assert nrc(c, b"\x19\x04\x12\x34\x56\x01") == 0x31
    assert nrc(c, b"\x19\x04\x9a\x02\x4b\x05") == 0x31
    assert nrc(c, b"\x19\x06\x9a\x02\x4b\x09") == 0x31
    assert nrc(c, b"\x19\x0a") == 0x12
    assert nrc(c, b"\x19\x02") == 0x13
    # no snapshot stored yet: positive response with DTC and status only
    assert c.request(b"\x19\x04\x9a\x02\x4b\x01").data == bytes.fromhex("59049a024b50")


# -------------------------------------------------------------------- 0x14
@pytest.mark.req("SYS-008")
def test_clear_dtc_and_redetect(bms):
    """Clear all -> 0x54 and status 0x50; a persisting fault is detected again."""
    ecu, _, c = bms
    ecu.set_insulation(100)
    for _ in range(3):
        ecu.tick(0.01)
    assert c.dtc_count(0x08) == 1
    assert c.clear_dtc().data == b"\x54"
    assert c.dtc_count(0xFF) == 6  # all at 0x50
    assert c.dtc_count(0x08) == 0
    for _ in range(3):
        ecu.tick(0.01)
    assert c.dtcs(0x08) == {0x9A0311: 0xAF}


@pytest.mark.req("SYS-008")
def test_clear_unknown_group(bms):
    """Clearing an unknown group -> 0x31; wrong length -> 0x13."""
    _, _, c = bms
    assert nrc(c, b"\x14\x12\x34\x56") == 0x31
    assert nrc(c, b"\x14\xff\xff") == 0x13


# -------------------------------------------------------------------- 0x31
@pytest.mark.req("SYS-016", "SYS-017")
def test_routine_with_response_pending(bms):
    """Insulation measurement (300 ms) -> 0x78 within P2 (50 ms), final 71 01 0201 00 07D0."""
    _, server, c = bms
    c.session(0x03)
    r = c.routine(0x01, 0x0201)
    assert r.data == bytes.fromhex("710102010007d0")
    assert r.pending == 1
    assert r.first_pending_after < server.t.p2
    assert 0.29 <= r.elapsed < 1.0
    assert c.routine(0x03, 0x0201).data == bytes.fromhex("7103020107d0")


@pytest.mark.req("SYS-017")
def test_response_pending_repeated_before_p2star(bms):
    """With P2* = 0.2 s a 300 ms routine gets at least 2 x 0x78 spaced < P2* (repeat at 0.8 x P2*)."""
    ecu, server, c = bms
    server.t.p2_star = 0.2
    c.session(0x03)
    r = c.routine(0x01, 0x0201)
    pend_times = [t for t, m in r.raw if m[:3] == b"\x7f\x31\x78"]
    assert len(pend_times) >= 2
    assert max(b - a for a, b in zip(pend_times, pend_times[1:], strict=False)) < 0.2


@pytest.mark.req("SYS-016")
def test_routine_preconditions(bms, inv):
    """Default session -> 0x7F; security-protected routine locked -> 0x33; results first -> 0x24."""
    _, _, c = bms
    assert nrc(c, b"\x31\x01\x02\x01") == 0x7F
    c.session(0x03)
    assert nrc(c, b"\x31\x01\x02\x02") == 0x33
    assert nrc(c, b"\x31\x03\x02\x01") == 0x24
    assert nrc(c, b"\x31\x01\x09\x99") == 0x31
    assert nrc(c, b"\x31\x04\x02\x01") == 0x12
    _, _, ci = inv
    ci.session(0x03)
    ci.unlock()
    r = ci.routine(0x01, 0x0301)
    assert r.data == bytes.fromhex("7101030100") + bytes.fromhex("001effec000a")


@pytest.mark.req("SYS-016")
def test_routine_start_stop(bms):
    """Cell balancing: start -> 71 01, stop -> 71 02, second stop -> 0x24."""
    _, _, c = bms
    c.session(0x03)
    c.unlock()
    assert c.routine(0x01, 0x0202).data == bytes.fromhex("7101020200")
    assert c.routine(0x02, 0x0202).data == bytes.fromhex("71020202")
    assert nrc(c, b"\x31\x02\x02\x02") == 0x24


# -------------------------------------------------------------------- 0x3E
@pytest.mark.req("SYS-018")
def test_tester_present(bms):
    """3E 00 -> 7E 00; 3E 80 -> no response; 3E 01 -> 0x12."""
    _, _, c = bms
    assert c.tester_present().data == b"\x7e\x00"
    assert c.tester_present(suppress=True) is None
    assert nrc(c, b"\x3e\x01") == 0x12


# ------------------------------------------------------- general / functional
@pytest.mark.req("SYS-019")
def test_unsupported_service(bms):
    """SID 0x23 (not implemented) -> 0x11."""
    _, _, c = bms
    assert nrc(c, b"\x23\x00") == 0x11


@pytest.mark.req("SYS-019")
def test_functional_addressing_suppresses_nrcs():
    """Functionally addressed 0x23 / 0x3E 0x01 / unknown DID produce no response at all."""
    ecu = Bms(DESC.ecus["bms"], VIN)
    server = UdsServer(ecu)
    tp = DirectTransport(server, functional=True)
    for req in (b"\x23\x00", b"\x3e\x01", b"\x22\xab\xcd", b"\x2e\x40\x10\x00\x00"):
        tp.send(req)
        assert tp.recv(0.1) is None
    tp.send(b"\x3e\x00")
    assert tp.recv(0.5) == b"\x7e\x00"
    tp.send(b"\x22\xf1")  # 0x13 is not in the suppressed list
    assert tp.recv(0.5) == b"\x7f\x22\x13"
    server.stop()


# -------------------------------------------------------------------- 0x11
@pytest.mark.req("SYS-020")
def test_ecu_reset(bms):
    """11 01 -> 51 01; afterwards default session and locked."""
    ecu, server, c = bms
    c.session(0x03)
    c.unlock()
    assert c.request(b"\x11\x01").data == b"\x51\x01"
    assert server.session == 1 and server.unlocked == 0 and ecu.reset_count == 1
    assert nrc(c, b"\x11\x02") == 0x12


# -------------------------------------------------------------------- 0x85
@pytest.mark.req("SYS-021")
def test_control_dtc_setting(bms):
    """85 02 freezes the fault memory while a fault is injected; 85 01 resumes it."""
    ecu, _, c = bms
    assert nrc(c, b"\x85\x02") == 0x7F
    c.session(0x03)
    assert c.request(b"\x85\x02").data == b"\xc5\x02"
    ecu.set_insulation(100)
    for _ in range(5):
        ecu.tick(0.01)
    assert c.dtc_count(0x01) == 0
    assert c.request(b"\x85\x01").data == b"\xc5\x01"
    for _ in range(3):
        ecu.tick(0.01)
    assert c.dtc_count(0x01) == 1


@pytest.mark.req("SYS-021", "SYS-009")
def test_dtc_setting_reenabled_on_default_session(bms):
    """Returning to the default session turns DTC setting back on."""
    ecu, _, c = bms
    c.session(0x03)
    c.request(b"\x85\x02")
    c.session(0x01)
    assert ecu.dtc.setting_enabled


# ------------------------------------------------------ length / sub-function
@pytest.mark.req("SYS-013")
def test_write_and_read_back_bytes_did(bms):
    """Programming date F199 (raw 4 bytes, security 0x01) is written and read back unchanged."""
    ecu, _, c = bms
    assert c.read_did(0xF199) == bytes([0x26, 0x12, 0x01, 0x00])
    c.session(0x03)
    c.unlock()
    assert c.write_did(0xF199, b"\x26\x12\x22\x01").data == b"\x6e\xf1\x99"
    assert c.read_did(0xF199) == b"\x26\x12\x22\x01"
    assert ecu.v["programming_date"] == b"\x26\x12\x22\x01"
    assert nrc(c, b"\x2e\xf1\x99\x01\x02\x03") == 0x13


@pytest.mark.req("SYS-011", "SYS-019")
def test_security_send_key_format_errors(bms):
    """sendKey for an unsupported level -> 0x12; key of the wrong length -> 0x13; a valid key still unlocks."""
    _, server, c = bms
    c.session(0x03)
    c.request(b"\x27\x01")
    assert nrc(c, b"\x27\x04\x00\x00\x00\x00") == 0x12
    assert nrc(c, b"\x27\x02\x00\x00") == 0x13
    assert server.unlocked == 0 and server.failed_attempts == 0  # malformed keys do not count
    c.unlock()
    assert server.unlocked == 1


@pytest.mark.req("SYS-018", "SYS-019")
def test_tester_present_length_errors(bms):
    """3E without a sub-function or with an extra byte -> 0x13."""
    _, _, c = bms
    assert nrc(c, b"\x3e") == 0x13
    assert nrc(c, b"\x3e\x00\x00") == 0x13
    assert c.tester_present().data == b"\x7e\x00"


@pytest.mark.req("SYS-020", "SYS-019")
def test_ecu_reset_length_error_keeps_session(bms):
    """11 01 with an extra byte -> 0x13 and the ECU is not reset."""
    ecu, server, c = bms
    c.session(0x03)
    assert nrc(c, b"\x11\x01\x00") == 0x13
    assert server.session == 0x03 and ecu.reset_count == 0


@pytest.mark.req("SYS-021", "SYS-019")
def test_control_dtc_setting_subfunctions(bms):
    """85 03 -> 0x12; 85 82 (suppressPosRsp) switches DTC setting off without a response."""
    ecu, _, c = bms
    c.session(0x03)
    assert nrc(c, b"\x85\x03") == 0x12
    assert ecu.dtc.setting_enabled
    assert c.request(b"\x85\x82", expect_response=False) is None
    assert not ecu.dtc.setting_enabled
    c.request(b"\x85\x01")
    assert ecu.dtc.setting_enabled


@pytest.mark.req("SYS-014", "SYS-019")
def test_read_dtc_info_length_errors(bms):
    """19 without a sub-function, or 19 01 without a status mask -> 0x13."""
    _, _, c = bms
    assert nrc(c, b"\x19") == 0x13
    assert nrc(c, b"\x19\x01") == 0x13
    assert nrc(c, b"\x19\x02\xff\x00") == 0x13
