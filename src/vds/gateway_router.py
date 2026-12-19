"""Gateway routing: DoIP diagnostic messages -> local UDS server or CAN ISO-TP ECUs.

For a CAN target the gateway acts as the tester on the powertrain CAN: it sends the request
on the ECU's physical request ID and forwards every response it receives (including NRC
0x78) back over DoIP, waiting P2client for the first response and P2*client after each
0x78. A target that does not answer sets the gateway's lost-communication DTC; requests
with the suppressPosRspMsgIndicationBit set are allowed to stay silent.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass

from .can_node import CanNode
from .ecus.gateway import Gateway
from .isotp import IsoTpChannel, IsoTpError, IsoTpParams
from .uds.server import UdsServer

SUPPRESSIBLE = {0x10, 0x11, 0x27, 0x31, 0x3E, 0x85}


def _suppressed(data: bytes) -> bool:
    return len(data) >= 2 and data[0] in SUPPRESSIBLE and bool(data[1] & 0x80)


@dataclass
class CanTarget:
    name: str
    channel: IsoTpChannel
    lost_comm_dtc: str


class GatewayRouter:
    def __init__(
        self,
        gateway: Gateway,
        server: UdsServer,
        node: CanNode,
        functional_address: int,
        functional_can_id: int,
        p2: float = 0.150,
        p2_star: float = 5.5,
    ) -> None:
        self.gw = gateway
        self.server = server
        self.node = node
        self.functional_address = functional_address
        self.functional_can_id = functional_can_id
        self.p2 = p2
        self.p2_star = p2_star
        self.can_targets: dict[int, CanTarget] = {}
        self._locks: dict[int, threading.Lock] = {}
        self._local_q: queue.Queue[bytes] = queue.Queue()
        server.send = self._local_q.put
        self.routed = 0

    def add_can_target(
        self, la: int, name: str, request_id: int, response_id: int, lost_comm_dtc: str
    ) -> None:
        ch = IsoTpChannel(self.node, request_id, response_id, IsoTpParams(block_size=0))
        self.can_targets[la] = CanTarget(name, ch, lost_comm_dtc)

    def targets(self) -> set[int]:
        return {self.gw.defn.logical_address, self.functional_address, *self.can_targets}

    def _lock(self, ta: int) -> threading.Lock:
        return self._locks.setdefault(ta, threading.Lock())

    # ---------------------------------------------------------------- routing
    def handle(self, sa: int, ta: int, data: bytes, respond: Callable[[int, bytes], None]) -> None:
        self.gw.count_routed()
        self.routed += 1
        if ta == self.functional_address:
            self._functional(data, respond)
            return
        with self._lock(ta):
            if ta == self.gw.defn.logical_address:
                self._drain(self._local_q)
                self.server.submit(data)
                self._collect(self._local_q.get, ta, data, respond)
                return
            target = self.can_targets[ta]
            target.channel.flush()
            try:
                target.channel.send(data)
            except IsoTpError:
                self.gw.dtc.report(target.lost_comm_dtc, True)
                return
            got = self._collect(target.channel.recv, ta, data, respond)
            if got:
                self.gw.dtc.report(target.lost_comm_dtc, False)
            elif not _suppressed(data):
                self.gw.dtc.report(target.lost_comm_dtc, True)

    @staticmethod
    def _drain(q: queue.Queue) -> None:
        while not q.empty():
            q.get_nowait()

    def _collect(self, get, src: int, req: bytes, respond: Callable[[int, bytes], None]) -> bool:
        """Forward responses until a final one; returns False if nothing arrived in time."""
        timeout = self.p2 if not _suppressed(req) else self.p2 / 3
        while True:
            try:
                msg = get(timeout=timeout)
            except queue.Empty:
                msg = None
            if msg is None:
                return False
            respond(src, msg)
            if len(msg) >= 3 and msg[0] == 0x7F and msg[2] == 0x78:
                timeout = self.p2_star
                continue
            return True

    def _functional(self, data: bytes, respond: Callable[[int, bytes], None]) -> None:
        """Functional request: local server + single frame on the CAN functional ID."""
        if len(data) > 7:
            return  # functional requests must fit a single frame
        for t in self.can_targets.values():
            t.channel.flush()
        self._drain(self._local_q)
        self.server.submit(data, functional=True)
        self.node.send(self.functional_can_id, (bytes([len(data)]) + data).ljust(8, b"\xcc"))
        sources = [(self.gw.defn.logical_address, self._local_q.get)]
        sources += [(la, t.channel.recv) for la, t in self.can_targets.items()]
        for la, get in sources:
            self._collect(get, la, data, respond)
