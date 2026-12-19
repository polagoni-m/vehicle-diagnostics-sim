"""Assembles the simulated EV diagnostic network.

    tester --DoIP (TCP/UDP, localhost)--> gateway --CAN (ISO-TP, virtual bus)--> BMS, inverter
                                                                   BMS --LIN (in-process)--> coolant pump
    XCP master --UDP--> inverter XCP slave          inverter --J1939 CAN (virtual)--> DM1 / EEC1

``SimNetwork.start()`` runs everything in real time (10 ms simulation tick on a thread);
``SimNetwork.step()`` advances the plant models without the thread, for deterministic tests.
Everything runs in one Python process on one host.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field

from . import description
from .can_node import CanNode
from .doip.protocol import mac_bytes
from .doip.server import DoipConfig, DoipServer
from .ecus.bms import Bms
from .ecus.gateway import Gateway
from .ecus.inverter import Inverter
from .gateway_router import GatewayRouter
from .isotp import IsoTpChannel, IsoTpParams
from .j1939 import DmDtc, J1939Broadcaster
from .uds.server import UdsServer, UdsTiming
from .xcp.slave import XcpSlave

INVERTER_J1939_SA = 0xEF


@dataclass
class NetworkConfig:
    tick: float = 0.010
    uds_timing: UdsTiming = field(default_factory=UdsTiming)
    max_sockets: int = 2
    initial_inactivity: float = 2.0
    alive_check_timeout: float = 0.5
    enable_xcp: bool = True
    enable_j1939: bool = True
    bam_gap: float = 0.060
    gateway_p2: float = 0.150


class SimNetwork:
    def __init__(self, config: NetworkConfig | None = None) -> None:
        self.cfg = config or NetworkConfig()
        self.desc = description.load()
        net = self.desc.network
        vin = net["doip"]["vin"]
        self.sim_t = 0.0
        clock = lambda: self.sim_t  # noqa: E731
        self.gateway = Gateway(self.desc.ecus["gateway"], vin, clock)
        self.bms = Bms(self.desc.ecus["bms"], vin, clock)
        self.inverter = Inverter(self.desc.ecus["inverter"], vin, clock)
        self.ecus = {"gateway": self.gateway, "bms": self.bms, "inverter": self.inverter}

        tag = uuid.uuid4().hex[:8]
        self.can_channel = f"pt-can-{tag}"
        self.j1939_channel = f"j1939-{tag}"
        self.nodes = {k: CanNode(self.can_channel, k) for k in ("gateway", "bms", "inverter")}
        func_id = net["can"]["functional_request_id"]

        # UDS servers on CAN for BMS and inverter
        self.servers: dict[str, UdsServer] = {}
        self.channels: dict[str, IsoTpChannel] = {}
        for key in ("bms", "inverter"):
            ecu, d = self.ecus[key], self.desc.ecus[key]
            srv = UdsServer(ecu, timing=UdsTiming(**vars(self.cfg.uds_timing)))
            ch = IsoTpChannel(
                self.nodes[key], d.response_id, d.request_id, IsoTpParams(block_size=8),
                on_message=srv.submit, functional_rx_id=func_id,
                on_functional=lambda data, s=srv: s.submit(data, functional=True),
            )  # fmt: skip
            srv.send = ch.send
            self.servers[key], self.channels[key] = srv, ch
        self.nodes["inverter"].add_handler(
            Bms.STATUS_CAN_ID, lambda m: self.inverter.on_bms_status(bytes(m.data))
        )

        # gateway: local UDS server + router + DoIP entity
        self.servers["gateway"] = UdsServer(self.gateway, timing=UdsTiming(**vars(self.cfg.uds_timing)))
        self.router = GatewayRouter(
            self.gateway, self.servers["gateway"], self.nodes["gateway"],
            net["doip"]["functional_address"], func_id, p2=self.cfg.gateway_p2,
        )  # fmt: skip
        self.router.add_can_target(
            0x1001,
            "bms",
            self.desc.ecus["bms"].request_id,
            self.desc.ecus["bms"].response_id,
            "lost_comm_bms",
        )
        self.router.add_can_target(
            0x1002,
            "inverter",
            self.desc.ecus["inverter"].request_id,
            self.desc.ecus["inverter"].response_id,
            "lost_comm_inverter",
        )
        self.doip = DoipServer(self.router, DoipConfig(
            logical_address=net["doip"]["entity_logical_address"], vin=vin,
            eid=mac_bytes(net["doip"]["eid"]), gid=mac_bytes(net["doip"]["gid"]),
            max_sockets=self.cfg.max_sockets, initial_inactivity=self.cfg.initial_inactivity,
            alive_check_timeout=self.cfg.alive_check_timeout,
        ))  # fmt: skip

        self.xcp = XcpSlave(self.inverter) if self.cfg.enable_xcp else None
        self.j1939_node = CanNode(self.j1939_channel, "inverter-j1939") if self.cfg.enable_j1939 else None
        self.j1939 = (
            J1939Broadcaster(self.j1939_node, INVERTER_J1939_SA, self.cfg.bam_gap)
            if self.j1939_node
            else None
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.overruns = 0
        self.ticks = 0
        self.tick_lateness: list[float] = []

    # ---------------------------------------------------------------- stepping
    def step(self, n: int = 1) -> None:
        for _ in range(n):
            dt = self.cfg.tick
            self.sim_t += dt
            self.ticks += 1
            for ecu in self.ecus.values():
                ecu.tick(dt)
            if self.bms.can_tx_enabled and self.ticks % 2 == 0:  # 20 ms status frame
                self.nodes["bms"].send(Bms.STATUS_CAN_ID, self.bms.status_frame())
            if self.j1939 is not None:
                self.j1939.tick(
                    self.sim_t, self.dm1_dtcs(), self.amber_lamp(), self.inverter.get("motor_speed")
                )

    def dm1_dtcs(self) -> list[DmDtc]:
        out = []
        for _code, rec in sorted(self.inverter.dtc.records.items()):
            d = rec.definition
            if rec.status & 0x01 and d.j1939_spn is not None:
                out.append(DmDtc(d.j1939_spn, d.j1939_fmi, rec.occurrence))
        return out

    def amber_lamp(self) -> bool:
        return any(r.status & 0x80 for r in self.inverter.dtc.records.values())

    def new_operation_cycle(self) -> None:
        for ecu in self.ecus.values():
            ecu.new_operation_cycle()

    # ---------------------------------------------------------------- realtime
    def start(self) -> SimNetwork:
        for node in self.nodes.values():
            node.start()
        for srv in self.servers.values():
            srv.start()
        self.doip.start()
        if self.xcp:
            self.xcp.start()
        if self.j1939:
            self.j1939_node.start()
            self.j1939.start()
        self._thread = threading.Thread(target=self._run, daemon=True, name="sim")
        self._thread.start()
        return self

    def _run(self) -> None:
        nxt = time.monotonic()
        while not self._stop.is_set():
            nxt += self.cfg.tick
            self.step()
            delay = nxt - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                self.overruns += 1
            self.tick_lateness.append(max(0.0, -delay))

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
        if self.j1939:
            self.j1939.stop()
            self.j1939_node.stop()
        if self.xcp:
            self.xcp.stop()
        self.doip.stop()
        for srv in self.servers.values():
            srv.stop()
        for node in self.nodes.values():
            node.stop()

    def __enter__(self) -> SimNetwork:
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()
