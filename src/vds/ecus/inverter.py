"""Traction inverter / motor controller model with an XCP-visible memory image.

Signals live in a little-endian byte image, as they would in controller RAM, so that the
UDS DIDs, the XCP slave (SHORT_UPLOAD / DAQ / DOWNLOAD) and the monitors all read the same
bytes. Memory map (also used by the XCP tests and the A2L-like table in the README):

  0x1000 f32 motor_temperature [degC]      0x2000 f32 cal_overtemp_limit  [degC]  (calibration)
  0x1004 f32 phase_current_u   [A]         0x2004 f32 cal_overcurrent_limit [A]   (calibration)
  0x1008 f32 phase_current_v   [A]         0x2008 f32 cal_speed_amplitude [rpm]   (calibration)
  0x100C f32 phase_current_w   [A]         0x200C f32 cal_current_amplitude [A]   (calibration)
  0x1010 f32 dc_link_voltage   [V]
  0x1014 f32 motor_speed       [rpm]
  0x1018 u32 tick_counter
"""

from __future__ import annotations

import math
import struct
import time

from ..description import EcuDef
from .base import Ecu

MEM_BASE, MEM_SIZE = 0x1000, 0x2000
CAL_BASE, CAL_SIZE = 0x2000, 0x0100

SIGNALS = {
    "motor_temperature": (0x1000, "<f"),
    "phase_current_u": (0x1004, "<f"),
    "phase_current_v": (0x1008, "<f"),
    "phase_current_w": (0x100C, "<f"),
    "dc_link_voltage": (0x1010, "<f"),
    "motor_speed": (0x1014, "<f"),
    "tick_counter": (0x1018, "<I"),
    "cal_overtemp_limit": (0x2000, "<f"),
    "cal_overcurrent_limit": (0x2004, "<f"),
    "cal_speed_amplitude": (0x2008, "<f"),
    "cal_current_amplitude": (0x200C, "<f"),
}

POLE_PAIRS = 4
SPEED_PERIOD_S = 4.0
BMS_TIMEOUT_S = 0.050


class Inverter(Ecu):
    def __init__(self, defn: EcuDef, vin: str, clock=None) -> None:
        super().__init__(defn, vin, clock)
        self.mem = bytearray(MEM_SIZE)
        self.t = 0.0
        self.theta = 0.0
        self.force_motor_temp: float | None = None
        self.force_phase_current: float | None = None
        self.sensor_offsets = (0.30, -0.20, 0.10)  # A, reported by the offset routine
        self.last_bms_rx: float | None = None
        self.bms_frames = 0
        self.wall = time.monotonic
        self.set("motor_temperature", 40.0)
        self.set("dc_link_voltage", 355.2)
        self.set("cal_overtemp_limit", 150.0)
        self.set("cal_overcurrent_limit", 600.0)
        self.set("cal_speed_amplitude", 3000.0)
        self.set("cal_current_amplitude", 200.0)
        self.write_hooks["overtemp_limit"] = self._write_overtemp_limit
        self._sync()

    # ---------------------------------------------------------------- memory
    def get(self, name: str) -> float:
        addr, fmt = SIGNALS[name]
        with self.lock:
            return struct.unpack_from(fmt, self.mem, addr - MEM_BASE)[0]

    def set(self, name: str, value: float) -> None:
        addr, fmt = SIGNALS[name]
        with self.lock:
            struct.pack_into(fmt, self.mem, addr - MEM_BASE, value)

    def read_mem(self, addr: int, n: int) -> bytes:
        if addr < MEM_BASE or addr + n > MEM_BASE + MEM_SIZE or n < 0:
            raise IndexError(addr)
        with self.lock:
            return bytes(self.mem[addr - MEM_BASE : addr - MEM_BASE + n])

    def write_mem(self, addr: int, data: bytes) -> None:
        """Calibration write (XCP DOWNLOAD). Only the calibration area is writable."""
        if addr < CAL_BASE or addr + len(data) > CAL_BASE + CAL_SIZE:
            raise PermissionError(addr)
        with self.lock:
            self.mem[addr - MEM_BASE : addr - MEM_BASE + len(data)] = data
        self._sync()

    def _write_overtemp_limit(self, value: float) -> bool:
        if not 50.0 <= value <= 200.0:
            return False
        self.set("cal_overtemp_limit", value)
        return True

    def _sync(self) -> None:
        """Mirror the memory image into the DID value store."""
        with self.lock:
            self.v["motor_temperature"] = self.get("motor_temperature")
            self.v["phase_currents"] = [self.get(f"phase_current_{p}") for p in "uvw"]
            self.v["dc_link_voltage"] = self.get("dc_link_voltage")
            self.v["motor_speed"] = self.get("motor_speed")
            self.v["overtemp_limit"] = self.get("cal_overtemp_limit")

    # ------------------------------------------------------------ CAN input
    def on_bms_status(self, data: bytes) -> None:
        self.last_bms_rx = self.wall()
        self.bms_frames += 1
        pack_v = int.from_bytes(data[0:2], "big") / 10.0
        self.set("dc_link_voltage", pack_v - 1.5)  # small cable drop in the model

    # ------------------------------------------------------------------ tick
    def tick(self, dt: float) -> None:
        self.t += dt
        amp = self.get("cal_speed_amplitude")
        speed = amp * math.sin(2 * math.pi * self.t / SPEED_PERIOD_S)
        f_el = abs(speed) / 60.0 * POLE_PAIRS
        self.theta = (self.theta + 2 * math.pi * f_el * dt) % (2 * math.pi)
        i_pk = self.get("cal_current_amplitude") * abs(speed) / max(amp, 1.0) + 20.0
        currents = [i_pk * math.sin(self.theta - k * 2 * math.pi / 3) for k in range(3)]
        if self.force_phase_current is not None:
            currents[0] = self.force_phase_current
        temp = self.get("motor_temperature")
        target = 40.0 + 0.15 * i_pk
        temp += (target - temp) * min(1.0, dt / 30.0)
        if self.force_motor_temp is not None:
            temp = self.force_motor_temp
        self.set("motor_speed", speed)
        for name, val in zip(
            ("phase_current_u", "phase_current_v", "phase_current_w"), currents, strict=True
        ):
            self.set(name, val)
        self.set("motor_temperature", temp)
        with self.lock:
            n = struct.unpack_from("<I", self.mem, 0x18)[0]
            struct.pack_into("<I", self.mem, 0x18, (n + 1) & 0xFFFFFFFF)
        self._sync()
        # monitors
        self.dtc.report("motor_overtemperature", temp > self.get("cal_overtemp_limit"))
        self.dtc.report(
            "phase_overcurrent", max(abs(c) for c in currents) > self.get("cal_overcurrent_limit")
        )
        if self.last_bms_rx is not None:
            self.dtc.report("lost_comm_bms", self.wall() - self.last_bms_rx > BMS_TIMEOUT_S)

    # -------------------------------------------------------------- routines
    def routine_current_sensor_offset_calibration(self, option: bytes) -> bytes:
        return b"".join(int(round(o * 100)).to_bytes(2, "big", signed=True) for o in self.sensor_offsets)
