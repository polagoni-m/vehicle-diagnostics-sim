"""DoIP entity (ISO 13400-2) on localhost TCP + UDP.

UDP: vehicle identification requests (plain / by EID / by VIN).
TCP: routing activation, diagnostic messages with positive/negative acknowledgement,
alive check of registered sockets, entity status, power mode, initial and general
inactivity timers. Diagnostic messages are handed to a *router* (the gateway), which
answers through a callback; each TCP connection has a worker thread for routed requests
so the reader stays free for alive-check responses.
"""

from __future__ import annotations

import queue
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from . import protocol as P


class Router(Protocol):
    def targets(self) -> set[int]: ...

    def handle(self, sa: int, ta: int, data: bytes, respond: Callable[[int, bytes], None]) -> None: ...


@dataclass
class DoipConfig:
    logical_address: int = 0x1000
    vin: str = "VDSIM00000000E001"
    eid: bytes = bytes(6)
    gid: bytes = bytes(6)
    host: str = "127.0.0.1"
    tcp_port: int = 0  # 0 = ephemeral (13400 in a real setup)
    udp_port: int = 0
    max_sockets: int = 2
    initial_inactivity: float = 2.0  # T_TCP_Initial_Inactivity
    general_inactivity: float = 300.0  # T_TCP_General_Inactivity
    alive_check_timeout: float = 0.5  # T_TCP_Alive_Check
    version: int = P.DEFAULT_VERSION


@dataclass
class _Conn:
    sock: socket.socket
    addr: tuple
    opened: float
    sa: int | None = None
    last_activity: float = 0.0
    alive: threading.Event = field(default_factory=threading.Event)
    closed: bool = False
    tx_lock: threading.Lock = field(default_factory=threading.Lock)
    work: queue.Queue = field(default_factory=queue.Queue)


class DoipServer:
    def __init__(self, router: Router, config: DoipConfig | None = None) -> None:
        self.router = router
        self.c = config or DoipConfig()
        self.conns: list[_Conn] = []
        self.lock = threading.RLock()
        self.events: list[tuple[float, str]] = []
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.tcp.bind((self.c.host, self.c.tcp_port))
        self.tcp.listen(8)
        self.tcp.settimeout(0.05)
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind((self.c.host, self.c.udp_port))
        self.udp.settimeout(0.05)
        self.tcp_port = self.tcp.getsockname()[1]
        self.udp_port = self.udp.getsockname()[1]

    # ------------------------------------------------------------- lifecycle
    def start(self) -> DoipServer:
        for target, name in ((self._accept_loop, "doip-accept"), (self._udp_loop, "doip-udp")):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        return self

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=1.0)
        with self.lock:
            for c in list(self.conns):
                self._close(c, "server stop")
        self.tcp.close()
        self.udp.close()

    def _log(self, text: str) -> None:
        self.events.append((time.monotonic(), text))

    # ------------------------------------------------------------------- UDP
    def _udp_loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.udp.recvfrom(4096)
            except (TimeoutError, OSError):
                continue
            if len(data) < 8:
                continue
            h = P.Header.parse(data)
            payload = data[8:]
            if not h.id_request_pattern_ok:
                self.udp.sendto(
                    P.pack(P.GENERIC_NACK, bytes([P.NACK_INCORRECT_PATTERN]), self.c.version), addr
                )
                continue
            if h.payload_type not in (P.VEHICLE_ID_REQ, P.VEHICLE_ID_REQ_EID, P.VEHICLE_ID_REQ_VIN):
                self.udp.sendto(
                    P.pack(P.GENERIC_NACK, bytes([P.NACK_UNKNOWN_PAYLOAD_TYPE]), self.c.version), addr
                )
                continue
            if h.length != len(payload) or not P.length_ok(h.payload_type, h.length):
                self.udp.sendto(
                    P.pack(P.GENERIC_NACK, bytes([P.NACK_INVALID_PAYLOAD_LENGTH]), self.c.version), addr
                )
                continue
            if h.payload_type == P.VEHICLE_ID_REQ_EID and payload != self.c.eid:
                continue
            if h.payload_type == P.VEHICLE_ID_REQ_VIN and payload.decode("ascii", "replace") != self.c.vin:
                continue
            ann = P.vehicle_announcement(self.c.vin, self.c.logical_address, self.c.eid, self.c.gid)
            self.udp.sendto(P.pack(P.VEHICLE_ANNOUNCEMENT, ann, self.c.version), addr)

    # ------------------------------------------------------------------- TCP
    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                sock, addr = self.tcp.accept()
            except (TimeoutError, OSError):
                continue
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(0.02)
            now = time.monotonic()
            conn = _Conn(sock, addr, now, last_activity=now)
            with self.lock:
                self.conns.append(conn)
            for target in (self._reader, self._worker):
                threading.Thread(target=target, args=(conn,), daemon=True, name="doip-conn").start()

    def _send(self, conn: _Conn, payload_type: int, payload: bytes = b"") -> None:
        if conn.closed:
            return
        try:
            with conn.tx_lock:
                conn.sock.sendall(P.pack(payload_type, payload, self.c.version))
        except OSError:
            self._close(conn, "send failed")

    def _close(self, conn: _Conn, why: str) -> None:
        with self.lock:
            if conn.closed:
                return
            conn.closed = True
            if conn in self.conns:
                self.conns.remove(conn)
        self._log(f"close {conn.addr[1]} sa={conn.sa} ({why})")
        try:
            conn.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        conn.sock.close()
        conn.work.put(None)

    def _recv_exact(self, conn: _Conn, n: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < n:
            if conn.closed or self._stop.is_set():
                return None
            now = time.monotonic()
            if conn.sa is None and now - conn.opened > self.c.initial_inactivity:
                self._close(conn, "initial inactivity")
                return None
            if conn.sa is not None and now - conn.last_activity > self.c.general_inactivity:
                self._close(conn, "general inactivity")
                return None
            try:
                chunk = conn.sock.recv(n - len(buf))
            except TimeoutError:
                continue
            except OSError:
                self._close(conn, "socket error")
                return None
            if not chunk:
                self._close(conn, "peer closed")
                return None
            buf += chunk
        return bytes(buf)

    def _reader(self, conn: _Conn) -> None:
        while not conn.closed and not self._stop.is_set():
            head = self._recv_exact(conn, 8)
            if head is None:
                return
            h = P.Header.parse(head)
            if not h.pattern_ok:
                self._send(conn, P.GENERIC_NACK, bytes([P.NACK_INCORRECT_PATTERN]))
                self._close(conn, "incorrect pattern")
                return
            if h.length > P.MAX_PAYLOAD:
                self._send(conn, P.GENERIC_NACK, bytes([P.NACK_MESSAGE_TOO_LARGE]))
                self._close(conn, "message too large")
                return
            payload = self._recv_exact(conn, h.length) if h.length else b""
            if payload is None:
                return
            conn.last_activity = time.monotonic()
            if h.payload_type not in P.KNOWN_TYPES:
                self._send(conn, P.GENERIC_NACK, bytes([P.NACK_UNKNOWN_PAYLOAD_TYPE]))
                continue
            if not P.length_ok(h.payload_type, h.length):
                self._send(conn, P.GENERIC_NACK, bytes([P.NACK_INVALID_PAYLOAD_LENGTH]))
                self._close(conn, "invalid payload length")
                return
            self._dispatch(conn, h.payload_type, payload)

    def _dispatch(self, conn: _Conn, ptype: int, payload: bytes) -> None:
        if ptype == P.ROUTING_ACTIVATION_REQ:
            self._routing_activation(conn, payload)
        elif ptype == P.ALIVE_CHECK_RES:
            conn.alive.set()
        elif ptype == P.DIAG_MESSAGE:
            self._diag_message(conn, payload)
        elif ptype == P.ENTITY_STATUS_REQ:
            with self.lock:
                n_open = len(self.conns)
            body = bytes([0x00, self.c.max_sockets, n_open]) + P.MAX_PAYLOAD.to_bytes(4, "big")
            self._send(conn, P.ENTITY_STATUS_RES, body)
        elif ptype == P.POWER_MODE_REQ:
            self._send(conn, P.POWER_MODE_RES, b"\x01")
        # other known types (announcements, responses) are ignored on TCP

    # ----------------------------------------------------- routing activation
    def alive_check(self, conn: _Conn) -> bool:
        conn.alive.clear()
        self._send(conn, P.ALIVE_CHECK_REQ)
        ok = conn.alive.wait(self.c.alive_check_timeout)
        self._log(f"alive check sa={conn.sa}: {'alive' if ok else 'no answer'}")
        if not ok:
            self._close(conn, "alive check failed")
        return ok

    def _routing_activation(self, conn: _Conn, payload: bytes) -> None:
        sa = int.from_bytes(payload[0:2], "big")
        act_type = payload[2]

        def reply(code: int, close: bool = False) -> None:
            body = (
                sa.to_bytes(2, "big") + self.c.logical_address.to_bytes(2, "big") + bytes([code]) + bytes(4)
            )
            self._send(conn, P.ROUTING_ACTIVATION_RES, body)
            self._log(f"routing activation sa={sa:#06x} -> {code:#04x}")
            if close:
                self._close(conn, f"routing activation denied {code:#04x}")

        if sa not in P.TESTER_SA_RANGE:
            return reply(P.RA_DENIED_UNKNOWN_SA, close=True)
        if act_type not in (0x00, 0x01):
            return reply(P.RA_DENIED_UNSUPPORTED_TYPE, close=True)
        if conn.sa is not None and conn.sa != sa:
            return reply(P.RA_DENIED_SA_DIFFERENT, close=True)
        if conn.sa == sa:
            return reply(P.RA_SUCCESS)
        with self.lock:
            others = [c for c in self.conns if c is not conn and c.sa is not None]
        same = [c for c in others if c.sa == sa]
        if same:
            if self.alive_check(same[0]):
                return reply(P.RA_DENIED_SA_ALREADY_REGISTERED, close=True)
            others.remove(same[0])
        if len(others) >= self.c.max_sockets:
            freed = [c for c in others if not self.alive_check(c)]
            if not freed:
                return reply(P.RA_DENIED_ALL_SOCKETS_REGISTERED, close=True)
        conn.sa = sa
        reply(P.RA_SUCCESS)

    # ---------------------------------------------------- diagnostic messages
    def _diag_message(self, conn: _Conn, payload: bytes) -> None:
        sa = int.from_bytes(payload[0:2], "big")
        ta = int.from_bytes(payload[2:4], "big")
        data = payload[4:]
        nack_head = ta.to_bytes(2, "big") + sa.to_bytes(2, "big")
        if conn.sa is None or conn.sa != sa:
            self._send(conn, P.DIAG_NACK, nack_head + bytes([P.DIAG_NACK_INVALID_SA]))
            self._close(conn, "diagnostic message with invalid source address")
            return
        if ta not in self.router.targets():
            self._send(conn, P.DIAG_NACK, nack_head + bytes([P.DIAG_NACK_UNKNOWN_TA]))
            return
        if len(data) > 4095:
            self._send(conn, P.DIAG_NACK, nack_head + bytes([P.DIAG_NACK_MESSAGE_TOO_LARGE]))
            return
        self._send(conn, P.DIAG_ACK, nack_head + b"\x00" + data[:5])
        conn.work.put((sa, ta, data))

    def _worker(self, conn: _Conn) -> None:
        while True:
            item = conn.work.get()
            if item is None or conn.closed:
                return
            sa, ta, data = item

            def respond(src: int, resp: bytes, _sa: int = sa) -> None:
                self._send(conn, P.DIAG_MESSAGE, src.to_bytes(2, "big") + _sa.to_bytes(2, "big") + resp)

            self.router.handle(sa, ta, data, respond)
