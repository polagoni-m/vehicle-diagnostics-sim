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
    assert 0.19 <= time.monotonic() - t0 < 1.5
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


def fc_frames(tb, *flow_status):
    """FC override that sends one flow control frame per given FlowStatus (0 CTS, 1 WAIT)."""

    def override():
        for fs in flow_status[:-1]:
            tb._tx(bytes([0x30 | fs, 0, 0]))
        return bytes([0x30 | flow_status[-1], 0, 0])

    return override


@pytest.mark.req("SYS-022")
def test_flow_control_wait_then_continue(link):
    """Receiver answers the FF with two FC WAIT frames, then CTS: the sender waits and completes."""
    a, b, ta, tb = link
    tb.fc_override = fc_frames(tb, 1, 1, 0)
    payload = bytes(range(40))
    ta.send(payload)
    assert tb.recv(1.0) == payload
    assert b.tx_count == 3 and ta.errors == []


@pytest.mark.req("SYS-023")
def test_too_many_flow_control_waits_abort(link):
    """More consecutive FC WAIT frames than max_wait_frames (2) abort the transmission."""
    a, b, ta, tb = link
    ta.p.max_wait_frames = 2
    tb.fc_override = fc_frames(tb, 1, 1, 1)
    with pytest.raises(IsoTpError, match="WAIT"):
        ta.send(bytes(30))
    assert a.tx_count == 1  # only the first frame went out
    assert tb.recv(0.3) is None


@pytest.mark.req("SYS-023")
def test_new_frame_interrupts_reception(link):
    """An SF or a new FF during a multi-frame reception replaces it (N_UNEXP_PDU); FF < 8 bytes is ignored."""
    a, b, ta, tb = link
    pad = b"\xcc" * 8

    def raw(data):
        a.send(0x7E1, (bytes(data) + pad)[:8])
        time.sleep(0.02)

    raw([0x10, 20, 1, 2, 3, 4, 5, 6])  # FF of 20 bytes, then an SF instead of the CFs
    raw([0x03, 0x22, 0xF1, 0x90])
    assert tb.recv(0.5) == b"\x22\xf1\x90"
    assert tb.errors.count("N_UNEXP_PDU") == 1

    raw([0x10, 20, 9, 9, 9, 9, 9, 9])  # abandoned FF
    raw([0x10, 10, 0, 1, 2, 3, 4, 5])  # new FF of 10 bytes
    raw([0x21, 6, 7, 8, 9])
    assert tb.recv(0.5) == bytes(range(10))
    assert tb.errors.count("N_UNEXP_PDU") == 2

    fc_before = b.tx_count
    raw([0x10, 5, 1, 2, 3, 4, 5, 0])  # FF length below 8 is not a valid multi-frame message
    assert b.tx_count == fc_before and tb.recv(0.1) is None

    ta.send(bytes(30))  # stale FCs from the injected FFs do not disturb a real transfer
    assert tb.recv(1.0) == bytes(30)
