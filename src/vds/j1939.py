"""SAE J1939 subset for the heavy-equipment side of the simulation.

* 29-bit identifier: priority(3) | EDP | DP | PF(8) | PS(8) | SA(8). PF < 240 is PDU1
  (PS = destination address, not part of the PGN); PF >= 240 is PDU2 (PS = group extension).
* SPN decoding with start bit, length, scale and offset (J1939-71 style).
* DM1 (PGN 65226) active DTCs: SPN (19 bit) + FMI (5 bit) + conversion method + occurrence
  count (7 bit), preceded by the lamp status bytes.
* BAM transport (J1939-21): TP.CM (PGN 60416, control byte 32) announces size and packet
  count, TP.DT (PGN 60160) carries 7 bytes per packet with a sequence number, 50-200 ms apart.

SPNs used by the simulated inverter are from the proprietary range and illustrative only.
"""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass

from .can_node import CanNode

PGN_DM1 = 0xFECA  # 65226
PGN_TP_CM = 0xEC00  # 60416
PGN_TP_DT = 0xEB00  # 60160
PGN_EEC1 = 0xF004  # 61444
GLOBAL = 0xFF
BAM_CONTROL = 32
BAM_GAP_S = 0.050  # minimum gap between TP.DT packets; the spec range is 50..200 ms
T1_S = 0.750  # receiver timeout between TP.DT packets


def make_id(priority: int, pgn: int, sa: int, da: int = GLOBAL) -> int:
    pf = (pgn >> 8) & 0xFF
    if pf < 240:
        pgn = (pgn & 0x3FF00) | da
    return ((priority & 0x7) << 26) | ((pgn & 0x3FFFF) << 8) | (sa & 0xFF)


def parse_id(can_id: int) -> tuple[int, int, int, int]:
    """Returns (priority, pgn, source address, destination address)."""
    priority = (can_id >> 26) & 0x7
    pdu = (can_id >> 8) & 0x3FFFF
    pf = (pdu >> 8) & 0xFF
    sa = can_id & 0xFF
    if pf < 240:
        return priority, pdu & 0x3FF00, sa, pdu & 0xFF
    return priority, pdu, sa, GLOBAL


@dataclass(frozen=True)
class Spn:
    spn: int
    start_bit: int
    length: int
    scale: float
    offset: float = 0.0

    def decode(self, data: bytes) -> float | None:
        raw = (int.from_bytes(data, "little") >> self.start_bit) & ((1 << self.length) - 1)
        if self.length >= 8 and (raw >> (self.length - 8)) > 0xFA:
            return None  # 0xFB..0xFF in the top byte: reserved / error / not available
        return raw * self.scale + self.offset

    def encode(self, value: float, data: bytearray) -> None:
        raw = int(round((value - self.offset) / self.scale)) & ((1 << self.length) - 1)
        word = int.from_bytes(data, "little")
        mask = ((1 << self.length) - 1) << self.start_bit
        word = (word & ~mask) | (raw << self.start_bit)
        data[:] = word.to_bytes(len(data), "little")


# EEC1 engine (here: e-machine) speed, SPN 190: bytes 4-5, 0.125 rpm/bit
SPN_190_SPEED = Spn(190, 24, 16, 0.125)


@dataclass(frozen=True)
class DmDtc:
    spn: int
    fmi: int
    oc: int = 1
    cm: int = 0


def encode_dm1(dtcs: list[DmDtc], amber_warning: bool = False) -> bytes:
    lamp = 0x04 if amber_warning else 0x00  # AWL bits 3-2 = 01
    head = bytes([lamp, 0xFF])
    if not dtcs:
        return head + bytes(4) + b"\xff\xff"
    body = b""
    for d in dtcs:
        body += bytes(
            [
                d.spn & 0xFF,
                (d.spn >> 8) & 0xFF,
                ((d.spn >> 16) & 0x7) << 5 | (d.fmi & 0x1F),
                (d.cm & 1) << 7 | min(126, d.oc) & 0x7F,
            ]
        )
    out = head + body
    return out.ljust(8, b"\xff")


def decode_dm1(data: bytes) -> tuple[int, list[DmDtc]]:
    lamp = data[0]
    dtcs = []
    for i in range(2, len(data) - 3, 4):
        b = data[i : i + 4]
        spn = b[0] | (b[1] << 8) | ((b[2] >> 5) << 16)
        fmi = b[2] & 0x1F
        if spn == 0 and fmi == 0:
            continue
        if b == b"\xff\xff\xff\xff":
            continue
        dtcs.append(DmDtc(spn, fmi, b[3] & 0x7F, b[3] >> 7))
    return lamp, dtcs


def bam_frames(pgn: int, data: bytes, sa: int, priority: int = 7) -> list[tuple[int, bytes]]:
    n = -(-len(data) // 7)
    cm = bytes([BAM_CONTROL, len(data) & 0xFF, len(data) >> 8, n, 0xFF]) + pgn.to_bytes(3, "little")
    frames = [(make_id(priority, PGN_TP_CM, sa, GLOBAL), cm)]
    for i in range(n):
        chunk = data[i * 7 : i * 7 + 7].ljust(7, b"\xff")
        frames.append((make_id(priority, PGN_TP_DT, sa, GLOBAL), bytes([i + 1]) + chunk))
    return frames


class BamReceiver:
    """Reassembles BAM sessions per source address."""

    def __init__(self) -> None:
        self.sessions: dict[int, dict] = {}
        self.errors: list[str] = []
        self.completed: list[tuple[int, int, bytes, list[float]]] = []  # (sa, pgn, data, dt times)

    def feed(self, can_id: int, data: bytes, t: float) -> tuple[int, bytes] | None:
        _, pgn, sa, _ = parse_id(can_id)
        if pgn == PGN_TP_CM and data[0] == BAM_CONTROL:
            if sa in self.sessions:
                self.errors.append("new BAM before previous completed")
            self.sessions[sa] = {
                "size": data[1] | (data[2] << 8), "n": data[3],
                "pgn": int.from_bytes(data[5:8], "little"), "buf": bytearray(), "next": 1, "t": [t],
            }  # fmt: skip
            return None
        if pgn == PGN_TP_DT and sa in self.sessions:
            s = self.sessions[sa]
            if t - s["t"][-1] > T1_S:
                self.errors.append("T1 timeout")
                del self.sessions[sa]
                return None
            if data[0] != s["next"]:
                self.errors.append(f"sequence {data[0]} != {s['next']}")
                del self.sessions[sa]
                return None
            s["buf"] += data[1:8]
            s["t"].append(t)
            s["next"] += 1
            if s["next"] > s["n"]:
                del self.sessions[sa]
                payload = bytes(s["buf"][: s["size"]])
                self.completed.append((sa, s["pgn"], payload, s["t"]))
                return s["pgn"], payload
        return None


class J1939Broadcaster:
    """Inverter J1939 node: DM1 every 1 s (BAM when > 8 bytes) and EEC1 speed every 100 ms."""

    def __init__(self, node: CanNode, sa: int, gap: float = BAM_GAP_S) -> None:
        self.node = node
        self.sa = sa
        self.gap = gap
        self._next_dm1 = 0.0
        self._next_eec1 = 0.0
        self._q: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._tx_loop, daemon=True, name="j1939-tx")
        self.sent_dm1 = 0

    def start(self) -> J1939Broadcaster:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._q.put(None)
        self._thread.join(timeout=1.0)

    def _tx_loop(self) -> None:
        while not self._stop.is_set():
            item = self._q.get()
            if item is None:
                return
            frames, gap = item
            for i, (cid, data) in enumerate(frames):
                if i >= 1 and gap:
                    time.sleep(gap)  # TP.CM -> TP.DT and TP.DT -> TP.DT spacing
                self.node.send(cid, data, extended=True)

    def send_dm1(self, dtcs: list[DmDtc], amber: bool) -> None:
        data = encode_dm1(dtcs, amber)
        if len(data) <= 8:
            self._q.put(([(make_id(6, PGN_DM1, self.sa), data)], 0.0))
        else:
            self._q.put((bam_frames(PGN_DM1, data, self.sa), self.gap))
        self.sent_dm1 += 1

    def tick(self, t: float, dtcs: list[DmDtc], amber: bool, speed_rpm: float) -> None:
        if t + 1e-9 >= self._next_eec1:
            self._next_eec1 += 0.100
            data = bytearray(b"\xff" * 8)
            SPN_190_SPEED.encode(abs(speed_rpm), data)
            self._q.put(([(make_id(3, PGN_EEC1, self.sa), bytes(data))], 0.0))
        if t + 1e-9 >= self._next_dm1:
            self._next_dm1 += 1.0
            self.send_dm1(dtcs, amber)
