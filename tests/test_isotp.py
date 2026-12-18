"""ISO-TP test cases on the python-can virtual bus, including corrupted and dropped frames."""

import time
import uuid

import pytest

from vds.can_node import CanNode
from vds.isotp import IsoTpChannel, IsoTpError, IsoTpParams, decode_stmin, encode_stmin


@pytest.fixture
def link():
    ch = f"isotp-{uuid.uuid4().hex[:8]}"
    a, b = CanNode(ch, "a").start(), CanNode(ch, "b").start()
    ta = IsoTpChannel(a, 0x7E1, 0x7E9, IsoTpParams(n_bs=0.2, n_cr=0.2))
    tb = IsoTpChannel(b, 0x7E9, 0x7E1, IsoTpParams(n_bs=0.2, n_cr=0.2))
    yield a, b, ta, tb
    a.stop()
    b.stop()


@pytest.mark.req("SYS-022")
def test_single_frame(link):
    """A 7-byte message travels as one padded single frame."""
    a, b, ta, tb = link
    ta.send(b"\x22\xf1\x90\x01\x02\x03\x04")
    assert tb.recv(1.0) == b"\x22\xf1\x90\x01\x02\x03\x04"
    assert a.tx_count == 1


@pytest.mark.req("SYS-022")
@pytest.mark.parametrize("size,bs", [(8, 8), (62, 8), (300, 0), (4095, 8), (4095, 32)])
def test_multi_frame_roundtrip(link, size, bs):
    """FF + CF segmentation with block size and flow control; frame count matches the formula."""
    a, b, ta, tb = link
    tb.p.block_size = bs
    payload = bytes(i & 0xFF for i in range(size))
    ta.send(payload)
    assert tb.recv(2.0) == payload
    n_cf = -(-(size - 6) // 7)
    assert a.tx_count == 1 + n_cf
    n_fc = 1 + ((n_cf - 1) // bs if bs else 0)
    assert b.tx_count == n_fc


@pytest.mark.req("SYS-022")
def test_stmin_respected(link):
    """Receiver STmin of 5 ms spaces 9 CFs by at least 8 x 5 ms."""
    a, b, ta, tb = link
    tb.p.stmin = 0.005
    tb.p.block_size = 0
    t0 = time.monotonic()
    ta.send(bytes(69))  # 6 + 9*7
    assert tb.recv(2.0) == bytes(69)
    assert time.monotonic() - t0 >= 8 * 0.005


@pytest.mark.req("SYS-022")
def test_stmin_encoding():
    """STmin byte encoding: 0x00-0x7F ms, 0xF1-0xF9 x100 us, reserved -> 127 ms."""
    assert encode_stmin(0.010) == 0x0A
    assert encode_stmin(0.0003) == 0xF3
    assert decode_stmin(0xF5) == pytest.approx(0.0005)
    assert decode_stmin(0x80) == 0.127


@pytest.mark.req("SYS-023")
def test_wrong_sequence_number_aborts(link):
    """A CF with a corrupted sequence number aborts reception: nothing is delivered."""
    a, b, ta, tb = link
    seen = {"n": 0}

    def corrupt(msg):
        if msg.data[0] >> 4 == 2:
            seen["n"] += 1
            if seen["n"] == 3:
                msg.data[0] = 0x2F  # SN 15 instead of 3
        return msg

    a.tx_hook = corrupt
    with pytest.raises(IsoTpError):  # receiver aborted, so the next FC never comes
        ta.send(bytes(100))
    assert tb.recv(0.1) is None
    assert "N_WRONG_SN" in tb.errors


@pytest.mark.req("SYS-023")
def test_missing_flow_control_times_out(link):
    """Peer never answers the FF with FC: sender aborts after N_Bs (0.2 s)."""
    a, b, ta, tb = link
    tb.fc_override = lambda: None
    t0 = time.monotonic()
    with pytest.raises(IsoTpError):
        ta.send(bytes(20))
    assert 0.19 <= time.monotonic() - t0 < 0.6
    assert "N_TIMEOUT_Bs" in ta.errors


@pytest.mark.req("SYS-023")
def test_missing_consecutive_frame_times_out(link):
    """A dropped CF leaves the receiver waiting; it aborts after N_Cr (0.2 s)."""
    a, b, ta, tb = link
    count = {"n": 0}

    def drop_second_cf(msg):
        if msg.data[0] >> 4 == 2:
            count["n"] += 1
            if count["n"] >= 2:
                return None
        return msg

    a.tx_hook = drop_second_cf
    ta.send(bytes(30))
    time.sleep(0.4)
    assert tb.recv(0.01) is None
    assert "N_TIMEOUT_Cr" in tb.errors


@pytest.mark.req("SYS-023")
def test_overflow_flow_control_aborts_sender(link):
    """FC with FlowStatus OVERFLOW aborts the transmission."""
    a, b, ta, tb = link
    tb.fc_override = lambda: bytes([0x32, 0, 0])
    with pytest.raises(IsoTpError):
        ta.send(bytes(50))
    assert "N_BUFFER_OVFLW" in ta.errors


@pytest.mark.req("SYS-022")
def test_length_limits(link):
    """Empty and >4095-byte messages are refused."""
    _, _, ta, _ = link
    with pytest.raises(IsoTpError):
        ta.send(b"")
    with pytest.raises(IsoTpError):
        ta.send(bytes(4096))
