"""In-process transport that connects a :class:`UdsClient` straight to a :class:`UdsServer`
(no bus). Used for service-level test cases; the CAN and DoIP paths have their own tests."""

from __future__ import annotations

import queue

from .server import UdsServer


class DirectTransport:
    def __init__(self, server: UdsServer, functional: bool = False) -> None:
        self.server = server
        self.functional = functional
        self._q: queue.Queue[bytes] = queue.Queue()
        server.send = self._q.put
        server.start()

    def send(self, data: bytes) -> None:
        self.server.submit(data, self.functional)

    def recv(self, timeout: float | None = None) -> bytes | None:
        try:
            if timeout == 0:
                return self._q.get_nowait()
            return self._q.get(timeout=timeout)
        except queue.Empty:
            return None
