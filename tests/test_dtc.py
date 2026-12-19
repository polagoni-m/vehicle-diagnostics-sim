"""Fault-memory test cases: status byte, debounce, confirmation, aging, healing, snapshots."""

import pytest

from vds import description
from vds.dtc import (
    CDTC,
    INITIAL_STATUS,
    PDTC,
    TF,
    TFSLC,
    TFTOC,
    TNCSLC,
    TNCTOC,
    WIR,
    DtcManager,
    status_str,
)

DESC = description.load()
BMS = DESC.ecus["bms"]


def make():
    values = {
        0x4001: b"\x0e\x10",
        0x4002: b"\xa0",
        0x4006: b"\x02\x58",
        0x4005: b"\x07\xd0",
        0x4007: b"\x00\x00",
    }
    mgr = DtcManager(BMS.dtcs, lambda did: values[did])
    return mgr, values


def fail(mgr, name, n):
    for _ in range(n):
        mgr.report(name, True)


def pass_(mgr, name, n):
    for _ in range(n):
        mgr.report(name, False)


@pytest.mark.req("SYS-001")
def test_initial_status_is_0x50():
    """Every DTC starts at 0x50 (TNCSLC|TNCTOC)."""
    mgr, _ = make()
    assert INITIAL_STATUS == 0x50
    assert all(r.status == 0x50 for r in mgr.records.values())
    assert status_str(0x50) == "TNCSLC|TNCTOC"


@pytest.mark.req("SYS-001")
def test_status_bit_positions():
    """Status bits sit at the ISO 14229-1 positions: TF 0x01 ... WIR 0x80."""
    assert (TF, TFTOC, PDTC, CDTC, TNCSLC, TFSLC, TNCTOC, WIR) == (1, 2, 4, 8, 0x10, 0x20, 0x40, 0x80)


@pytest.mark.req("SYS-001", "SYS-002")
def test_qualified_pass_clears_not_completed_bits():
    """A qualified pass from 0x50 gives status 0x00; a qualified failure gives 0x2F (+WIR 0x80 if set)."""
    mgr, _ = make()
    pass_(mgr, "cell_overvoltage", 3)
    assert mgr.status("cell_overvoltage") == 0x00
    fail(mgr, "cell_overvoltage", 3)
    assert mgr.status("cell_overvoltage") & 0x7F == 0x2F


@pytest.mark.req("SYS-002")
def test_debounce_glitch_does_not_set_tf():
    """Two failing samples below threshold 3, then passes: testFailed never set."""
    mgr, _ = make()
    fail(mgr, "cell_overvoltage", 2)
    pass_(mgr, "cell_overvoltage", 3)
    st = mgr.status("cell_overvoltage")
    assert not st & TF and not st & PDTC
    assert st & TNCTOC == 0  # test completed (passed) this cycle


@pytest.mark.req("SYS-002", "SYS-003")
def test_debounce_threshold_sets_failed_pending_and_confirmed():
    """Third failing sample qualifies the fault; confirm_cycles=1 confirms immediately."""
    mgr, _ = make()
    fail(mgr, "cell_overvoltage", 2)
    assert not mgr.status("cell_overvoltage") & TF
    fail(mgr, "cell_overvoltage", 1)
    st = mgr.status("cell_overvoltage")
    assert st == TF | TFTOC | PDTC | CDTC | TFSLC | WIR  # 0xAF
    assert st == 0xAF


@pytest.mark.req("SYS-003")
def test_two_cycle_confirmation():
    """cell_undervoltage (confirm_cycles=2) is pending after cycle 1, confirmed in cycle 2."""
    mgr, _ = make()
    fail(mgr, "cell_undervoltage", 3)
    st = mgr.status("cell_undervoltage")
    assert st & PDTC and not st & CDTC
    mgr.new_operation_cycle()
    assert mgr.status("cell_undervoltage") & PDTC  # failed cycle keeps pending
    fail(mgr, "cell_undervoltage", 3)
    assert mgr.status("cell_undervoltage") & CDTC


@pytest.mark.req("SYS-003")
def test_pending_cleared_after_passed_cycle():
    """A pending (unconfirmed) DTC is cleared after a cycle that completes without failure."""
    mgr, _ = make()
    fail(mgr, "cell_undervoltage", 3)
    mgr.new_operation_cycle()
    pass_(mgr, "cell_undervoltage", 3)
    mgr.new_operation_cycle()
    st = mgr.status("cell_undervoltage")
    assert not st & PDTC and not st & CDTC and st & TFSLC


@pytest.mark.req("SYS-004")
def test_aging_clears_confirmed_after_three_clean_cycles():
    """Confirmed DTC with aging_cycles=3 ages out after 3 fault-free tested cycles."""
    mgr, _ = make()
    fail(mgr, "cell_overvoltage", 3)
    pass_(mgr, "cell_overvoltage", 3)
    mgr.new_operation_cycle()  # cycle had a failure: no aging
    for i in range(1, 4):
        pass_(mgr, "cell_overvoltage", 3)
        mgr.new_operation_cycle()
        rec = mgr.records[mgr.code("cell_overvoltage")]
        if i < 3:
            assert rec.status & CDTC and rec.aging == i
    assert not mgr.status("cell_overvoltage") & CDTC
    assert mgr.status("cell_overvoltage") & TFSLC  # history remains until clear


@pytest.mark.req("SYS-004")
def test_aging_restarts_on_new_failure():
    """A failure during aging resets the aging counter to 0."""
    mgr, _ = make()
    fail(mgr, "cell_overvoltage", 3)
    mgr.new_operation_cycle()
    pass_(mgr, "cell_overvoltage", 3)
    mgr.new_operation_cycle()
    assert mgr.records[mgr.code("cell_overvoltage")].aging == 1
    fail(mgr, "cell_overvoltage", 3)
    assert mgr.records[mgr.code("cell_overvoltage")].aging == 0


@pytest.mark.req("SYS-004")
def test_untested_cycle_does_not_age():
    """A cycle where the monitor never ran does not advance aging."""
    mgr, _ = make()
    fail(mgr, "cell_overvoltage", 3)
    mgr.new_operation_cycle()
    mgr.new_operation_cycle()
    assert mgr.records[mgr.code("cell_overvoltage")].aging == 0


@pytest.mark.req("SYS-005")
def test_warning_indicator_heals_after_two_cycles():
    """WIR is set on confirmation and cleared after healing_cycles=2 clean cycles; CDTC stays."""
    mgr, _ = make()
    fail(mgr, "cell_overvoltage", 3)
    assert mgr.status("cell_overvoltage") & WIR
    mgr.new_operation_cycle()
    for _ in range(2):
        pass_(mgr, "cell_overvoltage", 3)
        mgr.new_operation_cycle()
    st = mgr.status("cell_overvoltage")
    assert not st & WIR and st & CDTC


@pytest.mark.req("SYS-005")
def test_no_warning_indicator_when_not_configured():
    """coolant_pump_fault is configured without warning indicator."""
    mgr, _ = make()
    fail(mgr, "coolant_pump_fault", 2)
    st = mgr.status("coolant_pump_fault")
    assert st & CDTC and not st & WIR


@pytest.mark.req("SYS-006")
def test_snapshot_first_and_latest():
    """Record 0x01 keeps the first occurrence, record 0x02 follows the latest occurrence."""
    mgr, values = make()
    fail(mgr, "cell_overvoltage", 3)
    pass_(mgr, "cell_overvoltage", 3)
    values[0x4002] = b"\x50"
    fail(mgr, "cell_overvoltage", 3)
    code = mgr.code("cell_overvoltage")
    snaps = mgr.snapshot(code, 0xFF)
    assert snaps[0x01][0x4002] == b"\xa0"
    assert snaps[0x02][0x4002] == b"\x50"
    assert list(snaps[0x01]) == [0x4001, 0x4002, 0x4006]
    assert mgr.snapshot(code, 0x07) == {}


@pytest.mark.req("SYS-007")
def test_extended_data_counters():
    """Occurrence counter counts testFailed rising edges; FDC is +127 at qualified failure."""
    mgr, _ = make()
    code = mgr.code("cell_overvoltage")
    for _ in range(3):
        fail(mgr, "cell_overvoltage", 3)
        pass_(mgr, "cell_overvoltage", 3)
    fail(mgr, "cell_overvoltage", 3)
    ext = mgr.extended_data(code, 0xFF)
    assert ext[0x01] == bytes([4])
    assert ext[0x02] == bytes([0])
    assert ext[0x03] == (127).to_bytes(1, "big", signed=True)
    pass_(mgr, "cell_overvoltage", 3)
    assert mgr.extended_data(code, 0x03)[0x03] == (-127).to_bytes(1, "big", signed=True)


@pytest.mark.req("SYS-008", "SYS-001")
def test_clear_all_and_single():
    """Clear single DTC, then all; unknown group is refused; status returns to 0x50."""
    mgr, _ = make()
    fail(mgr, "cell_overvoltage", 3)
    fail(mgr, "insulation_fault", 3)
    assert mgr.clear(mgr.code("cell_overvoltage"))
    assert mgr.status("cell_overvoltage") == 0x50
    assert mgr.status("insulation_fault") & CDTC
    assert not mgr.clear(0x123456)
    assert mgr.clear()
    assert all(r.status == 0x50 and not r.snapshots for r in mgr.records.values())


@pytest.mark.req("SYS-021")
def test_dtc_setting_off_freezes_status():
    """With DTC setting disabled, failing samples do not change the status."""
    mgr, _ = make()
    mgr.setting_enabled = False
    fail(mgr, "cell_overvoltage", 10)
    assert mgr.status("cell_overvoltage") == 0x50
    mgr.setting_enabled = True
    fail(mgr, "cell_overvoltage", 3)
    assert mgr.status("cell_overvoltage") & TF


@pytest.mark.req("SYS-014")
def test_mask_queries():
    """by_mask/count_by_mask select DTCs whose status AND mask is non-zero."""
    mgr, _ = make()
    fail(mgr, "cell_overvoltage", 3)
    fail(mgr, "cell_undervoltage", 3)
    assert mgr.count_by_mask(CDTC) == 1
    assert mgr.count_by_mask(PDTC) == 2
    assert {c for c, _ in mgr.by_mask(TF)} == {0x9A0117, 0x9A0116}
    assert mgr.count_by_mask(TNCSLC) == 4  # the four untested DTCs
