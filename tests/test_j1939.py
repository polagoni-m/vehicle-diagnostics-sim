"""J1939 test cases: identifiers, SPN decoding, DM1 encoding and BAM transport timing."""

import time

import pytest

from vds.can_node import CanNode
from vds.j1939 import (
    PGN_DM1,
    PGN_EEC1,
    PGN_TP_CM,
    PGN_TP_DT,
    SPN_190_SPEED,
    BamReceiver,
    DmDtc,
    bam_frames,
    decode_dm1,
    encode_dm1,
    make_id,
    parse_id,
)


@pytest.mark.req("SYS-038")
@pytest.mark.parametrize(
    "can_id,expected",
    [
        (0x0CF00400, (3, 61444, 0x00, 0xFF)),  # EEC1 from engine #1 (PDU2)
        (0x18FECAEF, (6, 65226, 0xEF, 0xFF)),  # DM1 from SA 0xEF
        (0x1CECFFEF, (7, 60416, 0xEF, 0xFF)),  # TP.CM broadcast (PDU1, DA global)
        (0x18EA00F9, (6, 59904, 0xF9, 0x00)),  # request PGN to DA 0x00 (PDU1)
    ],
)
def test_parse_identifier(can_id, expected):
    """29-bit IDs decode to (priority, PGN, SA, DA) for PDU1 and PDU2 formats."""
    assert parse_id(can_id) == expected
    prio, pgn, sa, da = expected
    assert make_id(prio, pgn, sa, da) == can_id


@pytest.mark.req("SYS-038")
def test_spn_190_decode():
    """SPN 190 bytes 4-5 at 0.125 rpm/bit: 0x1F40 -> 1000 rpm; 0xFFFF -> not available."""
    assert SPN_190_SPEED.decode(bytes.fromhex("ffffff401fffffff")) == 1000.0
    assert SPN_190_SPEED.decode(bytes.fromhex("ffffffffffffffff")) is None
    data = bytearray(b"\xff" * 8)
    SPN_190_SPEED.encode(2400.5, data)
    assert SPN_190_SPEED.decode(bytes(data)) == 2400.5


@pytest.mark.req("SYS-039")
def test_dm1_encoding():
    """SPN 520200 FMI 0 OC 3 packs as 08 F0 E0 03 (19-bit SPN, 5-bit FMI); no DTC -> zero DTC."""
    one = encode_dm1([DmDtc(520200, 0, 3)], amber_warning=True)
    assert one == bytes.fromhex("04ff08f0e003ffff")
    assert decode_dm1(one) == (0x04, [DmDtc(520200, 0, 3)])
    assert encode_dm1([]) == bytes.fromhex("00ff00000000ffff")
    assert decode_dm1(encode_dm1([]))[1] == []
    two = encode_dm1([DmDtc(520200, 0, 1), DmDtc(520201, 6, 2)])
    assert len(two) == 10 and decode_dm1(two)[1][1] == DmDtc(520201, 6, 2)


@pytest.mark.req("SYS-039")
def test_bam_frames_and_reassembly():
    """A 10-byte DM1 becomes TP.CM(BAM, 10 bytes, 2 packets) + 2 TP.DT; the receiver reassembles it."""
    data = encode_dm1([DmDtc(520200, 0, 1), DmDtc(520201, 6, 2)])
    frames = bam_frames(PGN_DM1, data, 0xEF)
    assert frames[0] == (0x1CECFFEF, bytes([32, 10, 0, 2, 0xFF, 0xCA, 0xFE, 0x00]))
    assert [f[1][0] for f in frames[1:]] == [1, 2]
    rx = BamReceiver()
    out = [rx.feed(cid, d, 0.05 * i) for i, (cid, d) in enumerate(frames)]
    assert out[-1] == (PGN_DM1, data)
    assert not rx.errors


@pytest.mark.req("SYS-039")
def test_bam_receiver_errors():
    """Out-of-order TP.DT and a T1 (750 ms) gap abort the session."""
    data = bytes(range(20))
    frames = bam_frames(PGN_DM1, data, 0x10)
    rx = BamReceiver()
    rx.feed(*frames[0], 0.0)
    assert rx.feed(frames[2][0], frames[2][1], 0.05) is None
    assert "sequence 2 != 1" in rx.errors[0]
    rx.feed(*frames[0], 1.0)
    rx.feed(*frames[1], 1.05)
    assert rx.feed(*frames[2], 2.0) is None
    assert any(e.startswith("T1 timeout") for e in rx.errors)


@pytest.mark.req("SYS-039", "SYS-037")
def test_dm1_broadcast_with_bam_on_network(net):
    """Two active inverter faults -> DM1 every 1 s via BAM with 50-200 ms TP.DT gaps; EEC1 every 100 ms."""
    listener = CanNode(net.j1939_channel, "j1939-listener")
    frames = []
    listener.add_any_handler(lambda m: frames.append((time.monotonic(), m.arbitration_id, bytes(m.data))))
    listener.start()
    net.inverter.force_motor_temp = 180.0
    net.inverter.force_phase_current = 900.0
    time.sleep(2.6)
    listener.stop()
    rx = BamReceiver()
    dm1 = []
    for t, cid, data in frames:
        got = rx.feed(cid, data, t)
        if got and got[0] == PGN_DM1:
            dm1.append(decode_dm1(got[1]))
    assert len(dm1) >= 1 and not rx.errors
    lamp, dtcs = dm1[-1]
    assert lamp == 0x04
    assert {(d.spn, d.fmi) for d in dtcs} == {(520200, 0), (520201, 6)}
    for _sa, _pgn, _data, times in rx.completed:
        gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
        assert all(0.050 <= g <= 0.200 for g in gaps), gaps
    eec1 = [t for t, cid, _ in frames if parse_id(cid)[1] == PGN_EEC1]
    period = (eec1[-1] - eec1[0]) / (len(eec1) - 1)
    assert abs(period - 0.100) < 0.010
    assert all(parse_id(cid)[1] in (PGN_EEC1, PGN_TP_CM, PGN_TP_DT, PGN_DM1) for _, cid, _ in frames)
