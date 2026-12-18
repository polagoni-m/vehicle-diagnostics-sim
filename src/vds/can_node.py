"""CAN endpoints on the python-can ``virtual`` interface (in-process bus, no SocketCAN needed).

Each :class:`CanNode` owns one bus endpoint and a receive thread that dispatches frames by
arbitration ID and calls periodic pollers (used by ISO-TP for its N_Cr / N_Bs timers).
``tx_hook`` / ``rx_enabled`` are the fault-injection points (drop, corrupt or delay frames,
or make a node go silent).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

import can

Handler = Callable[[can.Message], None]


class CanNode:
    def __init__(self, channel: str, name: str, interface: str = "virtual") -> None:
        self.name = name
        self.channel = channel
        self.bus = can.Bus(interface=interface, channel=channel, receive_own_messages=False)
        self.handlers: dict[int, list[Handler]] = {}
        self.any_handlers: list[Handler] = []
        self.pollers: list[Callable[[float], None]] = []
        self.tx_hook: Callable[[can.Message], can.Message | None] | None = None
        self.rx_enabled = True
        self.tx_enabled = True
        self.tx_count = 0
        self.rx_count = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._tx_lock = threading.Lock()

    # ------------------------------------------------------------------ setup
    def add_handler(self, can_id: int, fn: Handler) -> None:
        self.handlers.setdefault(can_id, []).append(fn)

    def add_any_handler(self, fn: Handler) -> None:
        self.any_handlers.append(fn)

    def add_poller(self, fn: Callable[[float], None]) -> None:
        self.pollers.append(fn)

    def start(self) -> CanNode:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name=f"can-{self.name}", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        self.bus.shutdown()

    # --------------------------------------------------------------------- tx
    def send(self, can_id: int, data: bytes, extended: bool = False) -> None:
        msg = can.Message(arbitration_id=can_id, data=bytes(data), is_extended_id=extended)
        if self.tx_hook is not None:
            msg = self.tx_hook(msg)
            if msg is None:
                return
        if not self.tx_enabled:
            return
        with self._tx_lock:
            self.bus.send(msg)
            self.tx_count += 1

    # --------------------------------------------------------------------- rx
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                msg = self.bus.recv(timeout=0.002)
            except Exception:  # bus shut down underneath us
                break
            now = time.monotonic()
            if msg is not None and self.rx_enabled:
                self.rx_count += 1
                for fn in self.any_handlers:
                    fn(msg)
                for fn in self.handlers.get(msg.arbitration_id, ()):
                    fn(msg)
            for poll in self.pollers:
                poll(now)


def candump_line(msg: can.Message, iface: str, t0: float = 0.0) -> str:
    """Format a frame like ``candump -L``: ``(sec.usec) iface ID#DATA``."""
    ident = f"{msg.arbitration_id:08X}" if msg.is_extended_id else f"{msg.arbitration_id:03X}"
    return f"({msg.timestamp - t0:017.6f}) {iface} {ident}#{bytes(msg.data).hex().upper()}"


class CanLogger:
    """Passive listener that records every frame on a channel (candump-style log)."""

    def __init__(self, channel: str, iface_name: str | None = None) -> None:
        self.node = CanNode(channel, f"log-{channel}")
        self.iface = iface_name or channel
        self.frames: list[can.Message] = []
        self.node.add_any_handler(self.frames.append)

    def start(self) -> CanLogger:
        self.node.start()
        return self

    def stop(self) -> None:
        self.node.stop()

    def lines(self, relative: bool = True) -> list[str]:
        t0 = self.frames[0].timestamp if (relative and self.frames) else 0.0
        return [candump_line(m, self.iface, t0) for m in self.frames]

    def write(self, path: str | Path) -> None:
        Path(path).write_text("\n".join(self.lines()) + "\n")
