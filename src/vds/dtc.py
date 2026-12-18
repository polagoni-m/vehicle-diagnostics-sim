"""Fault memory: ISO 14229-1 DTC status byte handling with debounce, confirmation,
aging and healing (warning indicator) counters and snapshot (freeze-frame) records.

Status bits (ISO 14229-1, Annex D):
  bit0 testFailed (TF)                         bit4 testNotCompletedSinceLastClear (TNCSLC)
  bit1 testFailedThisOperationCycle (TFTOC)    bit5 testFailedSinceLastClear (TFSLC)
  bit2 pendingDTC (PDTC)                       bit6 testNotCompletedThisOperationCycle (TNCTOC)
  bit3 confirmedDTC (CDTC)                     bit7 warningIndicatorRequested (WIR)

Behaviour model (close to a counter-based AUTOSAR Dem monitor):
  * a monitor reports pass/fail samples; a counter debounces them. When it reaches
    +threshold the test is "failed", at -threshold it is "passed".
  * first failure in an operation cycle sets PDTC and counts one failed cycle; after
    `confirm_cycles` failed cycles the DTC becomes confirmed (and WIR if configured).
  * a completed cycle without failure clears PDTC, advances the aging counter of a
    confirmed DTC (CDTC cleared after `aging_cycles`) and the healing counter of an
    active warning indicator (WIR cleared after `healing_cycles`).
  * snapshot record 0x01 = first occurrence, 0x02 = most recent occurrence.
  * extended data record 0x01 = occurrence counter, 0x02 = aging counter,
    0x03 = fault detection counter (signed, -128..127 scaled).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from .description import DtcDef

TF, TFTOC, PDTC, CDTC, TNCSLC, TFSLC, TNCTOC, WIR = (1 << i for i in range(8))
STATUS_AVAILABILITY_MASK = 0xFF
INITIAL_STATUS = TNCSLC | TNCTOC  # 0x50 after power-up of an empty memory / after clear
SNAPSHOT_FIRST, SNAPSHOT_LATEST = 0x01, 0x02
EXT_OCCURRENCE, EXT_AGING, EXT_FDC = 0x01, 0x02, 0x03
ALL_GROUPS = 0xFFFFFF


def status_str(status: int) -> str:
    names = ["TF", "TFTOC", "PDTC", "CDTC", "TNCSLC", "TFSLC", "TNCTOC", "WIR"]
    return "|".join(n for i, n in enumerate(names) if status & (1 << i)) or "-"


@dataclass
class DtcRecord:
    definition: DtcDef
    status: int = INITIAL_STATUS
    counter: int = 0  # debounce counter, -threshold..+threshold
    occurrence: int = 0
    failed_cycles: int = 0
    aging: int = 0
    healing: int = 0
    snapshots: dict[int, dict[int, bytes]] = field(default_factory=dict)

    def reset(self) -> None:
        self.status = INITIAL_STATUS
        self.counter = 0
        self.occurrence = 0
        self.failed_cycles = 0
        self.aging = 0
        self.healing = 0
        self.snapshots.clear()

    @property
    def fdc(self) -> int:
        """Fault detection counter scaled to the ISO range -128..127."""
        t = max(1, self.definition.debounce_threshold)
        return max(-128, min(127, round(self.counter * 127 / t)))


class DtcManager:
    def __init__(
        self,
        dtcs: dict[int, DtcDef],
        snapshot_source: Callable[[int], bytes],
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.records = {code: DtcRecord(d) for code, d in dtcs.items()}
        self._by_name = {d.name: code for code, d in dtcs.items()}
        self._snap = snapshot_source
        self._clock = clock or (lambda: 0.0)
        self.lock = threading.RLock()
        self.setting_enabled = True  # UDS 0x85 ControlDTCSetting
        self.cycle = 0
        self.events: list[tuple[float, int, str, int]] = []  # (time, code, event, status)

    # ---------------------------------------------------------------- monitors
    def code(self, name: str) -> int:
        return self._by_name[name]

    def report(self, name: str, failed: bool) -> None:
        """One monitor sample for DTC `name` (failed=True means the check failed)."""
        with self.lock:
            if not self.setting_enabled:
                return
            rec = self.records[self._by_name[name]]
            t = max(1, rec.definition.debounce_threshold)
            if failed:
                rec.counter = max(rec.counter, 0) + 1
                if rec.counter >= t:
                    rec.counter = t
                    self._qualify_failed(rec)
            else:
                rec.counter = min(rec.counter, 0) - 1
                if rec.counter <= -t:
                    rec.counter = -t
                    self._qualify_passed(rec)

    def _log(self, rec: DtcRecord, event: str) -> None:
        self.events.append((self._clock(), rec.definition.code, event, rec.status))

    def _qualify_failed(self, rec: DtcRecord) -> None:
        d = rec.definition
        rising = not rec.status & TF
        first_in_cycle = not rec.status & TFTOC
        rec.status |= TF | TFTOC | TFSLC | PDTC
        rec.status &= ~(TNCTOC | TNCSLC)
        if rising:
            rec.occurrence = min(255, rec.occurrence + 1)
            snap = self._capture(d)
            rec.snapshots.setdefault(SNAPSHOT_FIRST, snap)
            rec.snapshots[SNAPSHOT_LATEST] = snap
            self._log(rec, "failed")
        if first_in_cycle:
            rec.failed_cycles += 1
            rec.aging = 0
            rec.healing = 0
            if rec.failed_cycles >= d.confirm_cycles and not rec.status & CDTC:
                rec.status |= CDTC
                self._log(rec, "confirmed")
            if rec.status & CDTC and d.warning_indicator:
                rec.status |= WIR

    def _qualify_passed(self, rec: DtcRecord) -> None:
        falling = bool(rec.status & TF)
        rec.status &= ~(TF | TNCTOC | TNCSLC)
        if falling:
            self._log(rec, "passed")

    def _capture(self, d: DtcDef) -> dict[int, bytes]:
        return {did: self._snap(did) for did in d.snapshot_dids}

    # ---------------------------------------------------------- operation cycle
    def new_operation_cycle(self) -> None:
        """End the current operation cycle (e.g. ignition off) and start the next one."""
        with self.lock:
            self.cycle += 1
            for rec in self.records.values():
                d = rec.definition
                tested = not rec.status & TNCTOC
                failed = bool(rec.status & TFTOC)
                if tested and not failed:
                    if rec.status & PDTC:
                        rec.status &= ~PDTC
                        if not rec.status & CDTC:
                            rec.failed_cycles = 0
                    if rec.status & CDTC:
                        rec.aging += 1
                        if rec.aging >= d.aging_cycles:
                            rec.status &= ~CDTC
                            rec.failed_cycles = 0
                            self._log(rec, "aged")
                    if rec.status & WIR:
                        rec.healing += 1
                        if rec.healing >= d.healing_cycles:
                            rec.status &= ~WIR
                            self._log(rec, "healed")
                rec.status &= ~TFTOC
                rec.status |= TNCTOC
                rec.counter = 0

    # ------------------------------------------------------------------- clear
    def clear(self, group: int = ALL_GROUPS) -> bool:
        """ClearDiagnosticInformation. Returns False if the group/DTC is unknown."""
        with self.lock:
            if group == ALL_GROUPS:
                targets = list(self.records.values())
            elif group in self.records:
                targets = [self.records[group]]
            else:
                return False
            for rec in targets:
                rec.reset()
                self._log(rec, "cleared")
            return True

    # ----------------------------------------------------------------- queries
    def status(self, name_or_code: str | int) -> int:
        code = self._by_name[name_or_code] if isinstance(name_or_code, str) else name_or_code
        return self.records[code].status

    def by_mask(self, mask: int) -> list[tuple[int, int]]:
        with self.lock:
            return [
                (code, rec.status & STATUS_AVAILABILITY_MASK)
                for code, rec in sorted(self.records.items())
                if rec.status & mask & STATUS_AVAILABILITY_MASK
            ]

    def count_by_mask(self, mask: int) -> int:
        return len(self.by_mask(mask))

    def snapshot(self, code: int, record: int) -> dict[int, dict[int, bytes]]:
        """Snapshot records for `code`; record 0xFF returns all stored records."""
        with self.lock:
            snaps = self.records[code].snapshots
            if record == 0xFF:
                return dict(sorted(snaps.items()))
            return {record: snaps[record]} if record in snaps else {}

    def extended_data(self, code: int, record: int) -> dict[int, bytes]:
        with self.lock:
            rec = self.records[code]
            data = {
                EXT_OCCURRENCE: bytes([rec.occurrence]),
                EXT_AGING: bytes([min(255, rec.aging)]),
                EXT_FDC: rec.fdc.to_bytes(1, "big", signed=True),
            }
            if record == 0xFF:
                return data
            return {record: data[record]} if record in data else {}
