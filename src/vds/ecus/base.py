"""Common behaviour of a simulated ECU: DID store, fault memory, routines, monitors."""

from __future__ import annotations

import threading
from collections.abc import Callable

from ..description import EcuDef
from ..dtc import DtcManager


class RoutineError(Exception):
    """Raised by a routine handler; carries the NRC to return."""

    def __init__(self, nrc: int):
        super().__init__(f"NRC {nrc:#04x}")
        self.nrc = nrc


class Ecu:
    """Base ECU model. Subclasses implement :meth:`tick` (plant + monitors) and routines."""

    sw_version = "1.4.2"

    def __init__(self, defn: EcuDef, vin: str, clock: Callable[[], float] | None = None) -> None:
        self.defn = defn
        self.key = defn.key
        self.lock = threading.RLock()
        self.v: dict[str, object] = {
            "vin": vin,
            "ecu_serial_number": f"SN{defn.logical_address:04X}0001",
            "sw_version": self.sw_version,
            "active_session": 1,
            "programming_date": bytes([0x26, 0x12, 0x01, 0x00]),
        }
        self.dtc = DtcManager(defn.dtcs, self.read_did, clock)
        self.routine_results: dict[int, bytes] = {}
        self.routine_running: dict[int, bool] = {}
        self.write_hooks: dict[str, Callable[[object], bool]] = {}
        self.reset_count = 0

    # ------------------------------------------------------------------- DIDs
    def read_did(self, did: int) -> bytes:
        d = self.defn.dids[did]
        with self.lock:
            return d.encode(self.v[d.name])

    def write_did(self, did: int, data: bytes) -> bool:
        """Decode and store a DID value; returns False if the value is rejected."""
        d = self.defn.dids[did]
        value = d.decode(data)
        hook = self.write_hooks.get(d.name)
        if hook is not None and not hook(value):
            return False
        with self.lock:
            self.v[d.name] = value
        return True

    # --------------------------------------------------------------- routines
    def routine_start(self, rid: int, option: bytes) -> bytes:
        handler = getattr(self, f"routine_{self.defn.routines[rid].name}", None)
        if handler is None:
            raise RoutineError(0x31)
        result = handler(option)
        self.routine_results[rid] = result
        return result

    def routine_stop(self, rid: int) -> bytes:
        if not self.routine_running.get(rid):
            raise RoutineError(0x24)
        self.routine_running[rid] = False
        return b""

    # --------------------------------------------------------------- lifecycle
    def tick(self, dt: float) -> None:  # pragma: no cover - overridden
        pass

    def on_reset(self) -> None:
        self.reset_count += 1
        self.routine_running.clear()

    def new_operation_cycle(self) -> None:
        self.dtc.new_operation_cycle()
