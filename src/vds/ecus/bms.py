"""Battery management system model: 16 cell-group voltages/temperatures, insulation
resistance, SOC, coolant-pump control over LIN, and the DTC monitors."""

from __future__ import annotations

import struct

from ..description import EcuDef
from ..lin import CoolantPump, LinBus, LinMaster
from .base import Ecu

N_CELLS = 16
CELLS_PER_GROUP = 6  # pack voltage = 6 x sum of the 16 group voltages (96s pack model)
UV_LIMIT = 2.80
OT_LIMIT = 60.0
ISO_LIMIT_KOHM = 500


class Bms(Ecu):
    STATUS_CAN_ID = 0x100  # cyclic status frame on the powertrain CAN (read by the inverter)

    def __init__(self, defn: EcuDef, vin: str, clock=None) -> None:
        super().__init__(defn, vin, clock)
        self.v.update(
            cell_voltages=[3.700] * N_CELLS,
            cell_temperatures=[25.0] * N_CELLS,
            insulation_resistance=2000,
            cell_overvoltage_limit=4.250,
            coolant_pump_speed=0,
            pack_voltage=0.0,
            soc=0.0,
            max_cell_temperature=25.0,
        )
        self.write_hooks["cell_overvoltage_limit"] = lambda v: 3.5 <= v <= 4.5
        self.lin = LinBus()
        self.lin_master = LinMaster("bms", self.lin, [(CoolantPump.CMD, 0.010), (CoolantPump.STATUS, 0.010)])
        self.lin_master.publishes[CoolantPump.CMD] = self._pump_cmd
        self.lin_master.subscribes[CoolantPump.STATUS] = self._pump_status
        self.lin_master.on_error = self._lin_error
        self.pump = CoolantPump(self.lin)
        self.can_tx_enabled = True
        self._slot_left = 0.0
        self._update_derived()

    # ------------------------------------------------------------- plant model
    def _update_derived(self) -> None:
        cells = self.v["cell_voltages"]
        self.v["pack_voltage"] = round(CELLS_PER_GROUP * sum(cells), 1)
        avg = sum(cells) / len(cells)
        self.v["soc"] = max(0.0, min(100.0, (avg - 3.0) / 1.2 * 100.0))
        self.v["max_cell_temperature"] = max(self.v["cell_temperatures"])

    def set_cell_voltage(self, idx: int, volts: float) -> None:
        with self.lock:
            self.v["cell_voltages"][idx] = volts

    def set_cell_temperature(self, idx: int, degc: float) -> None:
        with self.lock:
            self.v["cell_temperatures"][idx] = degc

    def set_insulation(self, kohm: int) -> None:
        with self.lock:
            self.v["insulation_resistance"] = kohm

    def pump_request(self) -> int:
        t = self.v["max_cell_temperature"]
        if t < 30.0:
            return 0
        return int(min(4000, 1000 + (t - 30.0) * 200))

    # ------------------------------------------------------------------- LIN
    def _pump_cmd(self) -> bytes:
        req = self.pump_request()
        return bytes([1 if req else 0]) + req.to_bytes(2, "little") + b"\xff"

    def _pump_status(self, data: bytes) -> None:
        speed = int.from_bytes(data[0:2], "little")
        flags = data[3]
        with self.lock:
            self.v["coolant_pump_speed"] = speed
        self.dtc.report("lin_pump_no_response", False)
        self.dtc.report("coolant_pump_fault", bool(flags & 0x07))

    def _lin_error(self, frame_id: int, kind: str) -> None:
        if frame_id == CoolantPump.STATUS:
            self.dtc.report("lin_pump_no_response", True)

    # ------------------------------------------------------------------- tick
    def tick(self, dt: float) -> None:
        with self.lock:
            self._update_derived()
            cells = list(self.v["cell_voltages"])
            limit = self.v["cell_overvoltage_limit"]
            temps = self.v["cell_temperatures"]
            iso = self.v["insulation_resistance"]
        self.dtc.report("cell_overvoltage", max(cells) > limit)
        self.dtc.report("cell_undervoltage", min(cells) < UV_LIMIT)
        self.dtc.report("cell_overtemperature", max(temps) > OT_LIMIT)
        self.dtc.report("insulation_fault", iso < ISO_LIMIT_KOHM)
        # LIN master task: one schedule slot per 10 ms tick
        self.lin.t += dt
        self.pump.tick(dt)
        self._slot_left -= dt
        if self._slot_left <= 1e-9:
            _, slot = self.lin_master.run_slot()
            self._slot_left += slot

    def status_frame(self) -> bytes:
        """Cyclic BMS status (0x100): pack voltage 0.1 V, SOC 0.5 %, max temp +40 degC."""
        with self.lock:
            pv = int(self.v["pack_voltage"] * 10)
            soc = int(self.v["soc"] * 2)
            mt = int(self.v["max_cell_temperature"] + 40)
        return struct.pack(">HBB", pv, soc, max(0, min(255, mt))) + b"\x00" * 4

    # -------------------------------------------------------------- routines
    def routine_insulation_measurement(self, option: bytes) -> bytes:
        with self.lock:
            return int(self.v["insulation_resistance"]).to_bytes(2, "big")

    def routine_cell_balancing(self, option: bytes) -> bytes:
        rid = next(r.id for r in self.defn.routines.values() if r.name == "cell_balancing")
        self.routine_running[rid] = True
        return b""
