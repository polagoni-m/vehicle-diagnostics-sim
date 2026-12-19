"""DoIP (ISO 13400-2) test cases: discovery, routing activation, ACK/NACK, header errors,
alive check, inactivity, and gateway routing onto CAN."""

import time

import pytest

from vds.doip import protocol as P
from vds.doip.client import DoipClient, DoipNack, vehicle_identification
from vds.dtc import TF
from vds.uds.client import UdsClient, UdsTimeout

LOCAL = "127.0.0.1"


def connect(net, **kw):
    return DoipClient(LOCAL, net.doip.tcp_port, **kw).connect()


def eventually(cond, timeout=2.0):
    """The gateway updates its DTC after forwarding the response, so poll instead of racing it."""
    t_end = time.monotonic() + timeout
    while time.monotonic() < t_end:
        if cond():
            return True
        time.sleep(0.005)
    return bool(cond())


# --------------------------------------------------------------------- UDP
@pytest.mark.req("SYS-024")
def test_vehicle_identification(net):
    """Plain, EID and VIN requests return VIN, LA 0x1000, EID, GID; mismatches stay silent."""
    ptype, payload = vehicle_identification(LOCAL, net.doip.udp_port)
    assert ptype == P.VEHICLE_ANNOUNCEMENT and len(payload) == 33
    ann = P.parse_announcement(payload)
    assert ann["vin"] == "VDSIM00000000E001"
    assert ann["logical_address"] == 0x1000
    assert ann["eid"] == "02:00:00:00:10:00"
    assert vehicle_identification(LOCAL, net.doip.udp_port, eid=bytes.fromhex("020000001000"))[0] == 0x0004
    assert vehicle_identification(LOCAL, net.doip.udp_port, vin="VDSIM00000000E001")[0] == 0x0004
    assert vehicle_identification(LOCAL, net.doip.udp_port, version=0xFF)[0] == 0x0004  # default version
    assert vehicle_identification(LOCAL, net.doip.udp_port, eid=bytes(6), timeout=0.2) is None
    assert vehicle_identification(LOCAL, net.doip.udp_port, vin="X" * 17, timeout=0.2) is None


@pytest.mark.req("SYS-024", "SYS-026")
def test_udp_header_errors(net):
    """Wrong inverse version -> generic NACK 0x00; unknown type -> 0x01; bad length -> 0x04."""
    bad_pattern = bytes([0x02, 0x02, 0x00, 0x01, 0, 0, 0, 0])
    assert vehicle_identification(LOCAL, net.doip.udp_port, raw=bytes([0xFF, 0x01, 0, 1, 0, 0, 0, 0])) == (
        0x0000,
        b"\x00",
    )
    assert vehicle_identification(LOCAL, net.doip.udp_port, raw=bad_pattern) == (0x0000, b"\x00")
    assert vehicle_identification(LOCAL, net.doip.udp_port, raw=P.pack(0x1234)) == (0x0000, b"\x01")
    assert vehicle_identification(LOCAL, net.doip.udp_port, raw=P.pack(0x0002, b"\x01")) == (0x0000, b"\x04")


# ------------------------------------------------------------ activation
@pytest.mark.req("SYS-025", "SYS-026")
def test_protocol_values_match_iso_13400_2():
    """Header bytes, payload types, routing activation and NACK codes have the ISO 13400-2 values."""
    ra = P.pack(P.ROUTING_ACTIVATION_REQ, bytes.fromhex("0e800000000000"))
    assert ra.hex() == "02fd000500000007" + "0e800000000000"
    tcp_types = (P.VEHICLE_ANNOUNCEMENT, P.ROUTING_ACTIVATION_RES, P.ALIVE_CHECK_REQ, P.ALIVE_CHECK_RES)
    assert tcp_types == (4, 6, 7, 8)
    assert (P.DIAG_MESSAGE, P.DIAG_ACK, P.DIAG_NACK, P.ENTITY_STATUS_RES, P.POWER_MODE_RES) == (
        0x8001, 0x8002, 0x8003, 0x4002, 0x4004,
    )  # fmt: skip
    ra_codes = (
        P.RA_DENIED_UNKNOWN_SA, P.RA_DENIED_ALL_SOCKETS_REGISTERED, P.RA_DENIED_SA_DIFFERENT,
        P.RA_DENIED_SA_ALREADY_REGISTERED, P.RA_DENIED_MISSING_AUTH, P.RA_DENIED_UNSUPPORTED_TYPE, P.RA_SUCCESS,
    )  # fmt: skip
    assert ra_codes == (0x00, 0x01, 0x02, 0x03, 0x04, 0x06, 0x10)
    assert (P.NACK_INCORRECT_PATTERN, P.NACK_UNKNOWN_PAYLOAD_TYPE, P.NACK_MESSAGE_TOO_LARGE) == (0, 1, 2)
    assert (P.NACK_OUT_OF_MEMORY, P.NACK_INVALID_PAYLOAD_LENGTH) == (3, 4)
    assert (P.DIAG_NACK_INVALID_SA, P.DIAG_NACK_UNKNOWN_TA, P.DIAG_NACK_MESSAGE_TOO_LARGE) == (2, 3, 4)
    assert (P.DIAG_NACK_OUT_OF_MEMORY, P.DIAG_NACK_TARGET_UNREACHABLE) == (5, 6)


@pytest.mark.req("SYS-025")
def test_routing_activation_codes(net):
    """SA 0x0E80 -> 0x10; SA 0x1234 -> 0x00 (closed); activation type 0x05 -> 0x06 (closed)."""
    c = connect(net)
    assert c.activate() == P.RA_SUCCESS
    assert c.activate() == P.RA_SUCCESS  # re-activation on the same socket
    c.close()
    bad = connect(net)
    assert bad.activate(sa=0x1234) == P.RA_DENIED_UNKNOWN_SA
    assert bad.closed_by_peer.wait(1.0)
    bad2 = connect(net)
    assert bad2.activate(activation_type=0x05) == P.RA_DENIED_UNSUPPORTED_TYPE
    assert bad2.closed_by_peer.wait(1.0)


@pytest.mark.req("SYS-025")
def test_diag_before_activation_is_refused(net):
    """A diagnostic message on a socket without routing activation -> NACK 0x02, socket closed."""
    c = connect(net)
    assert c.send_diag(0x1001, b"\x3e\x00") == (P.DIAG_NACK, P.DIAG_NACK_INVALID_SA)
    assert c.closed_by_peer.wait(1.0)


@pytest.mark.req("SYS-025")
def test_activation_sa_different_from_registered(net):
    """Re-activating a registered socket with another SA -> 0x02."""
    c = connect(net)
    assert c.activate() == 0x10
    assert c.activate(sa=0x0E81) == P.RA_DENIED_SA_DIFFERENT


# ------------------------------------------------------------- diagnostics
@pytest.mark.req("SYS-026", "SYS-028")
def test_ack_precedes_routed_response(tester):
    """0x22 F190 to the BMS: 0x8002 ACK (code 0x00) arrives before the 0x8001 response."""
    tester.send(P.DIAG_MESSAGE, bytes.fromhex("0e80100122f190"))
    ptype, ack, t_ack = tester.acks.get(timeout=1.0)
    sa, data, t_resp = tester.diag.get(timeout=1.0)
    assert ptype == P.DIAG_ACK and ack[:4] == bytes.fromhex("10010e80") and ack[4] == 0x00
    assert sa == 0x1001 and data == b"\x62\xf1\x90" + b"VDSIM00000000E001"
    assert t_ack <= t_resp


@pytest.mark.req("SYS-026")
def test_unknown_target_address(tester):
    """Target 0x1234 is not routable -> NACK 0x03; the socket stays usable."""
    assert tester.send_diag(0x1234, b"\x3e\x00") == (P.DIAG_NACK, P.DIAG_NACK_UNKNOWN_TA)
    assert tester.send_diag(0x1001, b"\x3e\x00") == (P.DIAG_ACK, 0x00)


@pytest.mark.req("SYS-026")
def test_tcp_header_errors(net):
    """Unknown payload type -> NACK 0x01 (kept open); bad length -> 0x04 and bad pattern -> 0x00 (closed)."""
    c = connect(net)
    c.send(0x7777, b"\x00")
    assert c.wait_other() == (P.GENERIC_NACK, b"\x01")
    assert c.activate() == 0x10  # still open
    c.send(P.ROUTING_ACTIVATION_REQ, b"\x0e\x80\x00")
    assert c.wait_other() == (P.GENERIC_NACK, b"\x04")
    assert c.closed_by_peer.wait(1.0)
    c2 = connect(net)
    c2.send_raw(bytes([0x02, 0x00, 0x00, 0x05, 0, 0, 0, 7]) + bytes(7))
    assert c2.wait_other() == (P.GENERIC_NACK, b"\x00")
    assert c2.closed_by_peer.wait(1.0)


@pytest.mark.req("SYS-026")
def test_entity_status_and_power_mode(tester, net):
    """Entity status reports node type 0x00, max sockets 2, max data size; power mode ready."""
    tester.send(P.ENTITY_STATUS_REQ)
    ptype, body = tester.wait_other()
    assert ptype == P.ENTITY_STATUS_RES and body[0] == 0x00 and body[1] == 2
    assert int.from_bytes(body[3:7], "big") == P.MAX_PAYLOAD
    tester.send(P.POWER_MODE_REQ)
    assert tester.wait_other() == (P.POWER_MODE_RES, b"\x01")


# ----------------------------------------------------------- alive check
@pytest.mark.req("SYS-027")
def test_alive_check_keeps_live_socket(make_net):
    """max_sockets=1: a second tester triggers an alive check; the live first tester keeps the slot."""
    net = make_net(max_sockets=1, alive_check_timeout=0.2)
    a = connect(net)
    assert a.activate() == 0x10
    b = connect(net, sa=0x0E81)
    assert b.activate() == P.RA_DENIED_ALL_SOCKETS_REGISTERED
    assert a.alive_requests == 1
    assert b.closed_by_peer.wait(1.0)
    assert a.send_diag(0x1001, b"\x3e\x00") == (P.DIAG_ACK, 0)


@pytest.mark.req("SYS-027")
def test_alive_check_frees_dead_socket(make_net):
    """A registered tester that does not answer the alive check loses its slot to the new tester."""
    net = make_net(max_sockets=1, alive_check_timeout=0.2)
    dead = connect(net, answer_alive_check=False)
    assert dead.activate() == 0x10
    b = connect(net, sa=0x0E81)
    t0 = time.monotonic()
    assert b.activate() == P.RA_SUCCESS
    assert 0.19 <= time.monotonic() - t0 < 2.0
    assert dead.closed_by_peer.wait(1.0)


@pytest.mark.req("SYS-027")
def test_same_sa_on_new_socket(make_net):
    """The same SA on a second socket: alive -> 0x03; after the first socket dies the SA moves."""
    net = make_net(alive_check_timeout=0.2)
    a = connect(net)
    assert a.activate() == 0x10
    b = connect(net)
    assert b.activate() == 0x03  # denied: SA already registered on another socket
    a2 = connect(net, sa=0x0E90, answer_alive_check=False)
    assert a2.activate() == 0x10
    b2 = connect(net, sa=0x0E90)
    assert b2.activate() == 0x10


@pytest.mark.req("SYS-027")
def test_initial_inactivity_closes_socket(make_net):
    """A socket without routing activation is closed after the initial inactivity time (0.3 s)."""
    net = make_net(initial_inactivity=0.3)
    t0 = time.monotonic()  # before connect: the server's timer starts at accept
    c = connect(net)
    assert c.closed_by_peer.wait(3.0)
    assert 0.29 <= time.monotonic() - t0 < 2.0


# ---------------------------------------------------------------- gateway
@pytest.mark.req("SYS-028", "SYS-022")
def test_uds_over_doip_to_can_ecus(net, tester):
    """UDS client over DoIP: BMS multi-frame DID (32 bytes on CAN), inverter VIN, gateway local DID."""
    bms = UdsClient(tester.transport(0x1001), net.desc.ecus["bms"])
    assert bms.read_did(0x4003) == [3.7] * 16
    inv = UdsClient(tester.transport(0x1002), net.desc.ecus["inverter"])
    assert inv.read_did(0xF190) == "VDSIM00000000E001"
    gw = UdsClient(tester.transport(0x1000), net.desc.ecus["gateway"])
    assert gw.read_did(0x6001) >= 2


@pytest.mark.req("SYS-028", "SYS-017")
def test_response_pending_forwarded(net, tester):
    """BMS insulation routine over DoIP -> CAN: the 0x78 and the final response are both forwarded."""
    bms = UdsClient(tester.transport(0x1001), net.desc.ecus["bms"])
    bms.session(0x03)
    r = bms.routine(0x01, 0x0201)
    assert r.pending == 1 and r.data[:5] == bytes.fromhex("7101020100")


@pytest.mark.req("SYS-028")
def test_lost_communication_sets_gateway_dtc(net, tester):
    """A deaf BMS (CAN rx disabled): tester times out and the gateway sets lost_comm_bms; recovery heals TF."""
    bms = UdsClient(tester.transport(0x1001), net.desc.ecus["bms"], p2_client=0.4)
    net.nodes["bms"].rx_enabled = False
    with pytest.raises(UdsTimeout):
        bms.request(b"\x22\xf1\x90")
    assert eventually(lambda: net.gateway.dtc.status("lost_comm_bms") & TF)
    gw = UdsClient(tester.transport(0x1000), net.desc.ecus["gateway"])
    assert gw.dtcs(0x01) == {0xC10087: 0x2F}
    net.nodes["bms"].rx_enabled = True
    bms.request(b"\x22\xf1\x90")
    assert eventually(lambda: not net.gateway.dtc.status("lost_comm_bms") & TF)


@pytest.mark.req("SYS-028", "SYS-018")
def test_suppressed_tester_present_is_not_lost_comm(net, tester):
    """3E 80 through the gateway: no response forwarded and no lost-communication DTC."""
    bms = UdsClient(tester.transport(0x1001), net.desc.ecus["bms"])
    for _ in range(3):
        assert bms.tester_present(suppress=True) is None
    assert net.gateway.dtc.status("lost_comm_bms") == 0x50


@pytest.mark.req("SYS-028", "SYS-019")
def test_functional_request_fans_out(net, tester):
    """3E 00 to functional address 0xE400 is answered by gateway, BMS and inverter."""
    assert tester.send_diag(0xE400, b"\x3e\x00") == (P.DIAG_ACK, 0)
    got = set()
    for _ in range(3):
        sa, data = tester.recv_diag(1.0)
        assert data == b"\x7e\x00"
        got.add(sa)
    assert got == {0x1000, 0x1001, 0x1002}


@pytest.mark.req("SYS-026")
def test_nack_raises_in_uds_transport(tester):
    """The UDS transport adapter surfaces a DoIP NACK as an exception."""
    c = UdsClient(tester.transport(0x2222))
    with pytest.raises(DoipNack):
        c.request(b"\x3e\x00")
