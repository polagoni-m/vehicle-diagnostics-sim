"""End-to-end diagnostic test cases: inject a fault into the running simulation, then verify
DTC status, snapshot data and NRC behaviour with a UDS tester over DoIP -> gateway -> CAN."""

import time

import pytest

from vds.dtc import CDTC, PDTC, TF, WIR
from vds.uds.client import NegativeResponseError, UdsClient, UdsTimeout


def uds(net, tester, key, p2=0.4):
    la = net.desc.ecus[key].logical_address
    return UdsClient(tester.transport(la), net.desc.ecus[key], p2_client=p2)


def wait_for(pred, timeout=2.0, step=0.01):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if pred():
            return time.monotonic() - t0
        time.sleep(step)
    raise AssertionError("condition not reached")


@pytest.mark.req("SYS-036", "SYS-006", "SYS-028")
def test_cell_overvoltage_seen_over_doip(net, tester):
    """Cell 7 at 4.31 V -> 9A0117 confirmed with WIR; snapshot shows pack voltage incl. the fault."""
    bms = uds(net, tester, "bms")
    net.bms.set_cell_voltage(7, 4.31)
    wait_for(lambda: bms.dtcs(0x08).get(0x9A0117))
    status, recs = bms.snapshot(0x9A0117, 0x01)
    assert status & (CDTC | WIR) == CDTC | WIR
    pv = net.desc.ecus["bms"].dids[0x4001].decode(recs[0x01][0x4001])
    assert pv == pytest.approx(6 * (15 * 3.7 + 4.31), abs=0.05)


@pytest.mark.req("SYS-036", "SYS-003")
def test_cell_undervoltage_two_cycle_confirmation(net, tester):
    """Cell 2 at 2.5 V: pending in cycle 1, confirmed after the fault repeats in cycle 2."""
    bms = uds(net, tester, "bms")
    net.bms.set_cell_voltage(2, 2.5)
    wait_for(lambda: bms.dtcs(PDTC).get(0x9A0116))
    assert not bms.dtcs(0xFF)[0x9A0116] & CDTC
    net.new_operation_cycle()
    wait_for(lambda: bms.dtcs(CDTC).get(0x9A0116))


@pytest.mark.req("SYS-036", "SYS-016")
def test_insulation_fault_and_measurement_routine(net, tester):
    """Insulation 300 kOhm -> 9A0311; the measurement routine (with 0x78) reports 300 kOhm."""
    bms = uds(net, tester, "bms")
    net.bms.set_insulation(300)
    wait_for(lambda: bms.dtcs(TF).get(0x9A0311))
    bms.session(0x03)
    r = bms.routine(0x01, 0x0201)
    assert r.pending >= 1 and r.data[-2:] == (300).to_bytes(2, "big")


@pytest.mark.req("SYS-036")
def test_cell_overtemperature_drives_pump_and_dtc(net, tester):
    """Cell at 65 degC -> 9A024B; pump speed DID follows the hotter pack."""
    bms = uds(net, tester, "bms")
    net.bms.set_cell_temperature(0, 65.0)
    wait_for(lambda: bms.dtcs(0x08).get(0x9A024B))
    wait_for(lambda: bms.read_did(0x4007) > 3000)


@pytest.mark.req("SYS-037", "SYS-015")
def test_motor_overtemperature_over_doip(net, tester):
    """Motor forced to 170 degC -> 9B014B with snapshot motor temperature 170.0 degC."""
    inv = uds(net, tester, "inverter")
    net.inverter.force_motor_temp = 170.0
    wait_for(lambda: inv.dtcs(0x08).get(0x9B014B))
    _, recs = inv.snapshot(0x9B014B, 0x01)
    assert net.desc.ecus["inverter"].dids[0x5001].decode(recs[0x01][0x5001]) == 170.0
    _, ext = inv.extended_data(0x9B014B)
    assert ext[0x01] == 1


@pytest.mark.req("SYS-037")
def test_phase_overcurrent_single_sample(net, tester):
    """Phase U forced to 700 A (limit 600 A, debounce 1) -> 9B0219 confirmed."""
    inv = uds(net, tester, "inverter")
    net.inverter.force_phase_current = 700.0
    wait_for(lambda: inv.dtcs(0x08).get(0x9B0219))


@pytest.mark.req("SYS-037")
def test_bms_status_timeout_detected_by_inverter(net, tester):
    """BMS stops its 20 ms status frame -> inverter lost_comm_bms within 0.5 s; restored -> TF clears."""
    inv = uds(net, tester, "inverter")
    wait_for(lambda: net.inverter.bms_frames > 5)
    net.bms.can_tx_enabled = False
    dt = wait_for(lambda: net.inverter.dtc.status("lost_comm_bms") & TF)
    assert dt < 0.5
    assert inv.dtcs(0x01).get(0xC12287)
    net.bms.can_tx_enabled = True
    wait_for(lambda: not net.inverter.dtc.status("lost_comm_bms") & TF)


@pytest.mark.req("SYS-035", "SYS-028")
def test_lin_pump_faults_reach_tester(net, tester):
    """Silent LIN pump and a pump dry-run flag both appear as BMS DTCs read over DoIP."""
    bms = uds(net, tester, "bms")
    net.bms.pump.silent = True
    wait_for(lambda: bms.dtcs(0x08).get(0xC23087))
    net.bms.pump.silent = False
    net.bms.pump.fault_dry_run = True
    wait_for(lambda: bms.dtcs(0x08).get(0x9A0400))
    wait_for(lambda: not bms.dtcs(0x01).get(0xC23087))  # communication healthy again
    assert bms.dtcs(0x08).get(0xC23087)  # but still confirmed in history


@pytest.mark.req("SYS-004", "SYS-005", "SYS-028")
def test_aging_and_healing_over_doip(net, tester):
    """Over-temperature removed: WIR heals after 2 clean cycles, CDTC ages out after 3."""
    bms = uds(net, tester, "bms")
    net.bms.set_cell_temperature(0, 65.0)
    wait_for(lambda: bms.dtcs(0x08).get(0x9A024B))
    net.bms.set_cell_temperature(0, 25.0)
    wait_for(lambda: not bms.dtcs(0xFF)[0x9A024B] & TF)
    history = []
    for _ in range(4):
        net.new_operation_cycle()
        wait_for(lambda: not bms.dtcs(0xFF)[0x9A024B] & 0x40)  # monitor completed this cycle
        history.append(bms.dtcs(0xFF)[0x9A024B])
    # cycle 1 contained the failure; cycles 2-4 are clean (healing 2, aging 3)
    assert [bool(s & CDTC) for s in history] == [True, True, True, False]
    assert [bool(s & WIR) for s in history] == [True, True, False, False]
    assert history[3] & 0x20  # testFailedSinceLastClear remains


@pytest.mark.req("SYS-023", "SYS-028")
def test_corrupted_can_frame_in_response(net, tester):
    """BMS consecutive frame with a corrupted sequence number: gateway ISO-TP aborts, tester times out."""
    bms = uds(net, tester, "bms", p2=0.4)

    def corrupt(msg):
        if msg.arbitration_id == 0x7E9 and msg.data[0] == 0x22:
            msg.data[0] = 0x25
        return msg

    net.nodes["bms"].tx_hook = corrupt
    with pytest.raises(UdsTimeout):
        bms.request(b"\x22\x40\x03")
    assert "N_WRONG_SN" in net.router.can_targets[0x1001].channel.errors
    net.nodes["bms"].tx_hook = None
    assert len(bms.read_did_raw(0x4003)) == 32


@pytest.mark.req("SYS-011", "SYS-028")
def test_wrong_key_nrc_forwarded(net, tester):
    """A wrong SecurityAccess key to the inverter over DoIP -> NRC 0x35 forwarded by the gateway."""
    inv = uds(net, tester, "inverter")
    inv.session(0x03)
    inv.request(b"\x27\x01")
    with pytest.raises(NegativeResponseError) as e:
        inv.request(b"\x27\x02\x00\x00\x00\x01")
    assert e.value.nrc == 0x35


@pytest.mark.req("SYS-013", "SYS-037")
def test_uds_write_of_calibration_limit(net, tester):
    """UDS 0x2E on DID 0x5010 lowers the motor over-temperature limit to 60 degC -> DTC sets."""
    inv = uds(net, tester, "inverter")
    inv.session(0x03)
    inv.unlock()
    inv.write_did(0x5010, 60.0)
    assert inv.read_did(0x5010) == 60.0
    net.inverter.force_motor_temp = 70.0
    wait_for(lambda: inv.dtcs(0x01).get(0x9B014B))


@pytest.mark.req("SYS-008", "SYS-028")
def test_clear_over_doip_redetects_active_fault(net, tester):
    """Clear all DTCs over DoIP while the insulation fault persists: it returns after debounce."""
    bms = uds(net, tester, "bms")
    net.bms.set_insulation(100)
    wait_for(lambda: bms.dtcs(0x08).get(0x9A0311))
    net.bms.dtc.setting_enabled = True
    assert bms.clear_dtc().data == b"\x54"
    wait_for(lambda: bms.dtcs(0x08).get(0x9A0311))
