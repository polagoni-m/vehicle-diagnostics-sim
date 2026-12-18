"""ISO 15765-2 (ISO-TP) transport over classic CAN, normal addressing.

Frame types (first nibble of byte 0):
  0 single frame (SF)     [0L] data...           L = 1..7
  1 first frame (FF)      [1L LL] 6 data bytes   L = 8..4095 (12 bit)
  2 consecutive frame     [2N] 7 data bytes      N = sequence number 1..15,0,1...
  3 flow control (FC)     [3S BS STmin]          S = 0 CTS / 1 WAIT / 2 OVERFLOW

Timers implemented: N_Bs (sender waits for FC) and N_Cr (receiver waits for CF).
Errors are recorded in ``errors`` (N_WRONG_SN, N_TIMEOUT_Bs, N_TIMEOUT_Cr, N_UNEXP_PDU,
N_BUFFER_OVFLW) so test cases can assert on them.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import can

from .can_node import CanNode

MAX_LEN = 4095
PAD = 0xCC


class IsoTpError(Exception):
    pass


def encode_stmin(seconds: float) -> int:
    if seconds <= 0:
        return 0
    if seconds < 0.001:
        return 0xF0 + max(1, min(9, round(seconds * 10_000)))
    return min(0x7F, round(seconds * 1000))


def decode_stmin(raw: int) -> float:
    if raw <= 0x7F:
        return raw / 1000.0
    if 0xF1 <= raw <= 0xF9:
        return (raw - 0xF0) / 10_000.0
    return 0.127  # reserved values: use the maximum (ISO 15765-2)


@dataclass
class IsoTpParams:
    block_size: int = 8  # BS we announce as receiver (0 = no further FC)
    stmin: float = 0.0  # STmin we announce as receiver, seconds
    n_bs: float = 1.0  # sender timeout for FC
    n_cr: float = 1.0  # receiver timeout for CF
    padding: bool = True
    max_wait_frames: int = 10


class IsoTpChannel:
    """One ISO-TP link (tx_id -> peer, rx_id <- peer) on a :class:`CanNode`."""

    def __init__(
        self,
        node: CanNode,
        tx_id: int,
        rx_id: int,
        params: IsoTpParams | None = None,
        on_message: Callable[[bytes], None] | None = None,
        functional_rx_id: int | None = None,
        on_functional: Callable[[bytes], None] | None = None,
    ) -> None:
        self.node = node
        self.tx_id = tx_id
        self.rx_id = rx_id
        self.p = params or IsoTpParams()
        self.on_message = on_message
        self.rx_queue: queue.Queue[bytes] = queue.Queue()
        self.errors: list[str] = []
        self.fc_override: Callable[[], bytes | None] | None = None  # fault injection on our FC
        self._fc_q: queue.Queue[bytes] = queue.Queue()
        self._tx_lock = threading.Lock()
        self._rx_buf: bytearray | None = None
        self._rx_len = 0
        self._rx_sn = 0
        self._rx_block = 0
        self._rx_deadline = 0.0
        node.add_handler(rx_id, self._on_frame)
        node.add_poller(self._poll)
        if functional_rx_id is not None:
            self._on_functional = on_functional or self._deliver
            node.add_handler(functional_rx_id, self._on_functional_frame)

    # ------------------------------------------------------------------ util
    def _tx(self, payload: bytes) -> None:
        data = bytes(payload)
        if self.p.padding and len(data) < 8:
            data += bytes([PAD]) * (8 - len(data))
        self.node.send(self.tx_id, data)

    def _deliver(self, data: bytes) -> None:
        if self.on_message is not None:
            self.on_message(data)
        else:
            self.rx_queue.put(data)

    def recv(self, timeout: float | None = None) -> bytes | None:
        try:
            return self.rx_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def flush(self) -> None:
        while not self.rx_queue.empty():
            self.rx_queue.get_nowait()

    # -------------------------------------------------------------------- tx
    def send(self, data: bytes) -> None:
        """Blocking send of one message; raises IsoTpError on timeout/overflow."""
        data = bytes(data)
        if not 1 <= len(data) <= MAX_LEN:
            raise IsoTpError(f"length {len(data)} outside 1..{MAX_LEN}")
        with self._tx_lock:
            if len(data) <= 7:
                self._tx(bytes([len(data)]) + data)
                return
            while not self._fc_q.empty():
                self._fc_q.get_nowait()
            self._tx(bytes([0x10 | (len(data) >> 8), len(data) & 0xFF]) + data[:6])
            pos, sn = 6, 1
            while pos < len(data):
                bs, stmin = self._wait_fc()
                sent = 0
                while pos < len(data) and (bs == 0 or sent < bs):
                    if sent and stmin:
                        time.sleep(stmin)
                    self._tx(bytes([0x20 | sn]) + data[pos : pos + 7])
                    pos += 7
                    sn = (sn + 1) & 0x0F
                    sent += 1
                if bs == 0:
                    break

    def _wait_fc(self) -> tuple[int, float]:
        waits = 0
        while True:
            try:
                fc = self._fc_q.get(timeout=self.p.n_bs)
            except queue.Empty:
                self.errors.append("N_TIMEOUT_Bs")
                raise IsoTpError("N_Bs timeout waiting for flow control") from None
            fs = fc[0] & 0x0F
            if fs == 0:
                return fc[1], decode_stmin(fc[2])
            if fs == 1:
                waits += 1
                if waits > self.p.max_wait_frames:
                    raise IsoTpError("too many FC WAIT frames")
                continue
            self.errors.append("N_BUFFER_OVFLW")
            raise IsoTpError("receiver reported overflow")

    # -------------------------------------------------------------------- rx
    def _send_fc(self, fs: int = 0) -> None:
        if self.fc_override is not None:
            fc = self.fc_override()
            if fc is not None:
                self._tx(fc)
            return
        self._tx(bytes([0x30 | fs, self.p.block_size, encode_stmin(self.p.stmin)]))

    def _on_functional_frame(self, msg: can.Message) -> None:
        d = bytes(msg.data)
        if d and d[0] >> 4 == 0 and 1 <= (d[0] & 0x0F) <= 7:
            self._on_functional(d[1 : 1 + (d[0] & 0x0F)])

    def _on_frame(self, msg: can.Message) -> None:
        d = bytes(msg.data)
        if not d:
            return
        kind = d[0] >> 4
        if kind == 3:
            self._fc_q.put(d[:3])
            return
        if kind == 0:
            n = d[0] & 0x0F
            if 1 <= n <= 7 and len(d) >= 1 + n:
                if self._rx_buf is not None:
                    self.errors.append("N_UNEXP_PDU")
                    self._rx_buf = None
                self._deliver(d[1 : 1 + n])
            return
        if kind == 1:
            length = ((d[0] & 0x0F) << 8) | d[1]
            if length < 8:
                return
            if self._rx_buf is not None:
                self.errors.append("N_UNEXP_PDU")
            self._rx_buf = bytearray(d[2:8])
            self._rx_len = length
            self._rx_sn = 1
            self._rx_block = 0
            self._rx_deadline = time.monotonic() + self.p.n_cr
            self._send_fc(0)
            return
        if kind == 2:
            if self._rx_buf is None:
                return  # ignore unexpected CF
            sn = d[0] & 0x0F
            if sn != self._rx_sn:
                self.errors.append("N_WRONG_SN")
                self._rx_buf = None
                return
            self._rx_buf += d[1:8]
            self._rx_sn = (self._rx_sn + 1) & 0x0F
            self._rx_deadline = time.monotonic() + self.p.n_cr
            if len(self._rx_buf) >= self._rx_len:
                data = bytes(self._rx_buf[: self._rx_len])
                self._rx_buf = None
                self._deliver(data)
                return
            self._rx_block += 1
            if self.p.block_size and self._rx_block >= self.p.block_size:
                self._rx_block = 0
                self._send_fc(0)

    def _poll(self, now: float) -> None:
        if self._rx_buf is not None and now > self._rx_deadline:
            self.errors.append("N_TIMEOUT_Cr")
            self._rx_buf = None
