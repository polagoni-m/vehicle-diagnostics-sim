"""LIN 2.x frame layer on an in-process simulated bus (virtual time, no physical layer).

* Protected identifier: PID = ID(6 bit) | P0 << 6 | P1 << 7,
  P0 = ID0 ^ ID1 ^ ID2 ^ ID4, P1 = !(ID1 ^ ID3 ^ ID4 ^ ID5)
* Checksum: inverted 8-bit sum with carry wrap-around ("add with carry"). Classic checksum
  covers the data only (used for diagnostic frames 0x3C/0x3D), enhanced checksum also
  covers the PID (all other frames in LIN 2.x).
* Frame timing: T_frame_nominal = (34 + 10 * (N + 1)) * T_bit, T_frame_max = 1.4 x nominal.
* The master runs a schedule table (frame id, slot time); the node that publishes a frame
  answers the header; all subscribers validate the checksum.
* Go-to-sleep is the master request frame 0x3C with first data byte 0x00; any node may
  wake the cluster, after which the master waits 100 ms before sending headers again.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

BAUD = 19200
MASTER_REQ, SLAVE_RESP = 0x3C, 0x3D
WAKEUP_TO_HEADER_S = 0.100


class LinError(Exception):
    pass


def pid(frame_id: int) -> int:
    if not 0 <= frame_id <= 0x3F:
        raise LinError(f"frame id {frame_id:#x} outside 0..63")
    b = [(frame_id >> i) & 1 for i in range(6)]
    p0 = b[0] ^ b[1] ^ b[2] ^ b[4]
    p1 = 1 - (b[1] ^ b[3] ^ b[4] ^ b[5])
    return frame_id | (p0 << 6) | (p1 << 7)


def parse_pid(p: int) -> int:
    frame_id = p & 0x3F
    if pid(frame_id) != p:
        raise LinError(f"PID {p:#04x} has wrong parity")
    return frame_id


def checksum(data: bytes, protected_id: int | None = None) -> int:
    s = protected_id or 0
    for byte in data:
        s += byte
        if s > 0xFF:
            s -= 0xFF
    return (~s) & 0xFF


def uses_classic(frame_id: int) -> bool:
    return frame_id in (MASTER_REQ, SLAVE_RESP)


def frame_checksum(frame_id: int, data: bytes) -> int:
    return checksum(data, None if uses_classic(frame_id) else pid(frame_id))


def frame_time(n_data: int, baud: int = BAUD) -> tuple[float, float]:
    nominal = (34 + 10 * (n_data + 1)) / baud
    return nominal, 1.4 * nominal


@dataclass
class LinResult:
    frame_id: int
    status: str  # ok | no_response | checksum_error | asleep
    data: bytes = b""
    t: float = 0.0


@dataclass
class LinNode:
    name: str
    publishes: dict[int, Callable[[], bytes | None]] = field(default_factory=dict)
    subscribes: dict[int, Callable[[bytes], None]] = field(default_factory=dict)
    on_error: Callable[[int, str], None] | None = None
    awake: bool = True

    def go_to_sleep(self) -> None:
        self.awake = False

    def wake(self) -> None:
        self.awake = True


class LinBus:
    def __init__(self, baud: int = BAUD) -> None:
        self.baud = baud
        self.nodes: list[LinNode] = []
        self.t = 0.0
        self.asleep = False
        self.log: list[LinResult] = []
        # fault injection
        self.corrupt_checksum: set[int] = set()
        self.wakeup_requests: list[tuple[float, str]] = []

    def attach(self, node: LinNode) -> LinNode:
        self.nodes.append(node)
        return node

    def transfer(self, frame_id: int) -> LinResult:
        """Master sends the header for ``frame_id``; the publisher (if any) responds."""
        if self.asleep:
            return LinResult(frame_id, "asleep", t=self.t)
        p = pid(frame_id)
        parse_pid(p)  # receivers check the parity
        publisher = None
        data = None
        for node in self.nodes:
            if node.awake and frame_id in node.publishes:
                data = node.publishes[frame_id]()
                if data is not None:
                    publisher = node
                    break
        if publisher is None or data is None:
            res = LinResult(frame_id, "no_response", t=self.t)
            for node in self.nodes:
                if frame_id in node.subscribes and node.on_error:
                    node.on_error(frame_id, "no_response")
            self.log.append(res)
            return res
        cs = frame_checksum(frame_id, data)
        if frame_id in self.corrupt_checksum:
            cs ^= 0x5A
        status = "ok"
        for node in self.nodes:
            if node is publisher or frame_id not in node.subscribes or not node.awake:
                continue
            if checksum(data, None if uses_classic(frame_id) else p) != cs:
                status = "checksum_error"
                if node.on_error:
                    node.on_error(frame_id, "checksum_error")
            else:
                node.subscribes[frame_id](bytes(data))
        res = LinResult(frame_id, status, bytes(data), self.t)
        self.log.append(res)
        return res

    def sleep(self) -> None:
        self.asleep = True
        for node in self.nodes:
            node.go_to_sleep()

    def wakeup(self, source: str) -> None:
        """Wakeup pulse from any node: every node becomes awake."""
        self.wakeup_requests.append((self.t, source))
        self.asleep = False
        for node in self.nodes:
            node.wake()


class LinMaster(LinNode):
    """Master task: walks a schedule table, one slot per call to :meth:`run_slot`."""

    def __init__(self, name: str, bus: LinBus, schedule: list[tuple[int, float]]) -> None:
        super().__init__(name)
        self.bus = bus
        self.schedule = schedule
        self.index = 0
        self.diag_queue: list[bytes] = []
        self.diag_response: bytes | None = None
        self.resume_at = 0.0
        self.publishes[MASTER_REQ] = self._master_request
        self.subscribes[SLAVE_RESP] = self._slave_response
        self._pending_req: bytes | None = None
        self._expect_resp = False
        bus.attach(self)

    def validate_schedule(self) -> list[str]:
        """Each slot must be long enough for the worst-case frame time of an 8-byte frame."""
        _, tmax = frame_time(8, self.bus.baud)
        return [
            f"slot {i} ({fid:#04x}) {dt * 1000:.1f} ms < {tmax * 1000:.2f} ms"
            for i, (fid, dt) in enumerate(self.schedule)
            if dt < tmax
        ]

    def _master_request(self) -> bytes | None:
        return self._pending_req

    def _slave_response(self, data: bytes) -> None:
        self.diag_response = data

    def send_diag(self, payload: bytes) -> None:
        """Queue an 8-byte master request (0x3C); a 0x3D slot follows it."""
        self.diag_queue.append(bytes(payload).ljust(8, b"\xff"))

    def goto_sleep(self) -> None:
        self.send_diag(bytes([0x00]) + b"\xff" * 7)

    def run_slot(self) -> tuple[LinResult | None, float]:
        """Runs one slot; returns (result, slot duration)."""
        if self.bus.asleep:
            return None, 0.010
        if self.bus.t < self.resume_at:
            return None, 0.010
        if self._expect_resp:
            self._expect_resp = False
            res = self.bus.transfer(SLAVE_RESP)
            return res, 0.010
        if self.diag_queue:
            self._pending_req = self.diag_queue.pop(0)
            res = self.bus.transfer(MASTER_REQ)
            req = self._pending_req
            self._pending_req = None
            if req[0] == 0x00:
                self.bus.sleep()
            else:
                self._expect_resp = True
            return res, 0.010
        fid, dt = self.schedule[self.index]
        self.index = (self.index + 1) % len(self.schedule)
        return self.bus.transfer(fid), dt

    def wake(self) -> None:
        super().wake()
        self.resume_at = self.bus.t + WAKEUP_TO_HEADER_S


class CoolantPump(LinNode):
    """LIN slave: electric coolant pump. Frames: 0x20 command (subscribed), 0x21 status."""

    CMD, STATUS = 0x20, 0x21
    NAD = 0x0A
    SUPPLIER_ID = 0x7FFF  # LIN "wildcard" supplier ID, used here as a neutral demo value
    FUNCTION_ID = 0x0042
    VARIANT = 0x01

    def __init__(self, bus: LinBus) -> None:
        super().__init__("coolant_pump")
        self.enable = False
        self.speed_req = 0
        self.speed = 0.0
        self.temp_c = 30
        self.response_error = False
        self.fault_dry_run = False
        self.fault_overcurrent = False
        self.silent = False  # fault injection: does not answer its status header
        self._diag_resp: bytes | None = None
        self.publishes[self.STATUS] = self._status
        self.publishes[SLAVE_RESP] = self._diag
        self.subscribes[self.CMD] = self._cmd
        self.subscribes[MASTER_REQ] = self._master_req
        self.on_error = self._error
        bus.attach(self)

    def _error(self, frame_id: int, kind: str) -> None:
        if kind == "checksum_error" and frame_id == self.CMD:
            self.response_error = True  # LIN 2.x response_error signal

    def _cmd(self, data: bytes) -> None:
        self.enable = bool(data[0] & 0x01)
        self.speed_req = int.from_bytes(data[1:3], "little")

    def _master_req(self, data: bytes) -> None:
        if data[0] == 0x00:
            return  # go-to-sleep, handled by the bus
        nad, pci, sid = data[0], data[1], data[2]
        if nad not in (self.NAD, 0x7F) or pci != 0x06:
            return
        if sid == 0xB2 and data[3] == 0x00:  # ReadByIdentifier, LIN product identification
            self._diag_resp = (
                bytes([self.NAD, 0x06, 0xF2])
                + self.SUPPLIER_ID.to_bytes(2, "little")
                + self.FUNCTION_ID.to_bytes(2, "little")
                + bytes([self.VARIANT])
            )
        else:
            self._diag_resp = bytes([self.NAD, 0x03, 0x7F, sid, 0x12, 0xFF, 0xFF, 0xFF])

    def _diag(self) -> bytes | None:
        resp, self._diag_resp = self._diag_resp, None
        return resp

    def _status(self) -> bytes | None:
        if self.silent:
            return None
        flags = (self.fault_dry_run << 0) | (self.fault_overcurrent << 1) | (self.response_error << 7)
        self.response_error = False
        return int(self.speed).to_bytes(2, "little") + bytes([self.temp_c + 40, flags])

    def tick(self, dt: float) -> None:
        if not self.awake:
            return
        target = self.speed_req if self.enable and not self.fault_dry_run else 0
        self.speed += (target - self.speed) * min(1.0, dt / 0.2)

    def request_wakeup(self, bus: LinBus) -> None:
        bus.wakeup(self.name)
