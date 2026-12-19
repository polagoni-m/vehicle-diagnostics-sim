"""DoIP tester: UDP vehicle discovery and a TCP connection with routing activation.

``DoipClient.transport(ta)`` returns an object with ``send``/``recv`` so the generic
:class:`vds.uds.client.UdsClient` runs unchanged over DoIP.
"""

from __future__ import annotations

import queue
import socket
import threading
import time

from . import protocol as P


class DoipNack(Exception):
    def __init__(self, code: int):
        super().__init__(f"diagnostic message NACK {code:#04x}")
        self.code = code


def vehicle_identification(
    host: str,
    port: int,
    eid: bytes | None = None,
    vin: str | None = None,
    timeout: float = 0.5,
    version: int = P.DEFAULT_VERSION,
    raw: bytes | None = None,
) -> tuple[int, bytes] | None:
    """Send one identification request over UDP; returns (payload type, payload) or None."""
    if raw is not None:
        msg = raw
    elif eid is not None:
        msg = P.pack(P.VEHICLE_ID_REQ_EID, eid, version)
    elif vin is not None:
        msg = P.pack(P.VEHICLE_ID_REQ_VIN, vin.encode("ascii"), version)
    else:
        msg = P.pack(P.VEHICLE_ID_REQ, b"", version)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(msg, (host, port))
        try:
            data, _ = s.recvfrom(4096)
        except TimeoutError:
            return None
    h = P.Header.parse(data)
    return h.payload_type, data[8 : 8 + h.length]


class DoipClient:
    def __init__(
        self,
        host: str,
        port: int,
        sa: int = 0x0E80,
        version: int = P.DEFAULT_VERSION,
        answer_alive_check: bool = True,
    ) -> None:
        self.host, self.port, self.sa, self.version = host, port, sa, version
        self.answer_alive_check = answer_alive_check
        self.sock: socket.socket | None = None
        self.acks: queue.Queue = queue.Queue()
        self.diag: queue.Queue = queue.Queue()
        self.other: queue.Queue = queue.Queue()
        self.alive_requests = 0
        self.closed_by_peer = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ connection
    def connect(self) -> DoipClient:
        self.sock = socket.create_connection((self.host, self.port), timeout=2.0)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(None)
        self._thread = threading.Thread(target=self._reader, daemon=True, name="doip-client")
        self._thread.start()
        return self

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.sock.close()

    def send_raw(self, data: bytes) -> None:
        self.sock.sendall(data)

    def send(self, payload_type: int, payload: bytes = b"") -> None:
        self.send_raw(P.pack(payload_type, payload, self.version))

    def _recv_exact(self, n: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < n:
            try:
                chunk = self.sock.recv(n - len(buf))
            except OSError:
                return None
            if not chunk:
                return None
            buf += chunk
        return bytes(buf)

    def _reader(self) -> None:
        while True:
            head = self._recv_exact(8)
            if head is None:
                self.closed_by_peer.set()
                return
            h = P.Header.parse(head)
            payload = self._recv_exact(h.length) if h.length else b""
            if payload is None:
                self.closed_by_peer.set()
                return
            t = time.monotonic()
            if h.payload_type == P.ALIVE_CHECK_REQ:
                self.alive_requests += 1
                if self.answer_alive_check:
                    self.send(P.ALIVE_CHECK_RES, self.sa.to_bytes(2, "big"))
            elif h.payload_type in (P.DIAG_ACK, P.DIAG_NACK):
                self.acks.put((h.payload_type, payload, t))
            elif h.payload_type == P.DIAG_MESSAGE:
                self.diag.put((int.from_bytes(payload[0:2], "big"), payload[4:], t))
            else:
                self.other.put((h.payload_type, payload, t))

    def wait_other(self, timeout: float = 1.0) -> tuple[int, bytes] | None:
        try:
            ptype, payload, _ = self.other.get(timeout=timeout)
            return ptype, payload
        except queue.Empty:
            return None

    # ------------------------------------------------------------- services
    def activate(self, activation_type: int = 0x00, sa: int | None = None) -> int:
        sa = self.sa if sa is None else sa
        self.send(P.ROUTING_ACTIVATION_REQ, sa.to_bytes(2, "big") + bytes([activation_type]) + bytes(4))
        res = self.wait_other(2.0)
        if res is None or res[0] != P.ROUTING_ACTIVATION_RES:
            raise TimeoutError("no routing activation response")
        return res[1][4]

    def send_diag(self, ta: int, data: bytes, sa: int | None = None, timeout: float = 1.0) -> tuple[int, int]:
        """Send a diagnostic message; returns (payload type of ack, ack/nack code)."""
        sa = self.sa if sa is None else sa
        self.send(P.DIAG_MESSAGE, sa.to_bytes(2, "big") + ta.to_bytes(2, "big") + bytes(data))
        try:
            ptype, payload, _ = self.acks.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("no diagnostic message acknowledgement") from None
        return ptype, payload[4]

    def recv_diag(self, timeout: float | None = None) -> tuple[int, bytes] | None:
        try:
            sa, data, _ = self.diag.get(timeout=timeout) if timeout != 0 else self.diag.get_nowait()
            return sa, data
        except queue.Empty:
            return None

    def transport(self, ta: int) -> _DoipUdsTransport:
        return _DoipUdsTransport(self, ta)


class _DoipUdsTransport:
    """Adapter for UdsClient: send() waits for the DoIP ACK, recv() filters by source."""

    def __init__(self, client: DoipClient, ta: int) -> None:
        self.c = client
        self.ta = ta
        self.last_ack_s: float | None = None

    def send(self, data: bytes) -> None:
        t0 = time.monotonic()
        ptype, code = self.c.send_diag(self.ta, data)
        self.last_ack_s = time.monotonic() - t0
        if ptype != P.DIAG_ACK:
            raise DoipNack(code)

    def recv(self, timeout: float | None = None) -> bytes | None:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if deadline is None:
                got = self.c.recv_diag(None)
            else:
                remaining = deadline - time.monotonic()
                got = self.c.recv_diag(remaining if remaining > 0 else 0)
            if got is None:
                return None
            sa, data = got
            if sa == self.ta:
                return data
