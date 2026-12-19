"""Minimal XCP-on-Ethernet (UDP) master for measurement (upload, DAQ) and calibration (download)."""

from __future__ import annotations

import queue
import socket
import struct
import threading
import time
from dataclasses import dataclass, field

from . import constants as X


class XcpError(Exception):
    def __init__(self, code: int):
        super().__init__(f"XCP error {code:#04x} {X.ERROR_NAMES.get(code, '?')}")
        self.code = code


@dataclass
class Signal:
    name: str
    addr: int
    fmt: str  # struct format, little-endian (Intel byte order)

    @property
    def size(self) -> int:
        return struct.calcsize(self.fmt)


@dataclass
class DaqSample:
    pid: int
    host_time: float
    slave_ts_us: int | None
    values: dict[str, float]


@dataclass
class DaqConfig:
    event: int
    signals: list[Signal]
    prescaler: int = 1
    samples: list[DaqSample] = field(default_factory=list)


class XcpMaster:
    def __init__(self, host: str, port: int, timeout: float = 0.5) -> None:
        self.addr = (host, port)
        self.timeout = timeout
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.ctr = 0
        self._res: queue.Queue[bytes] = queue.Queue()
        self.daq: list[DaqConfig] = []
        self._pid_map: dict[int, tuple[DaqConfig, bool]] = {}
        self.dto_received = 0
        self.unknown_dto = 0
        self.slave_ctr_gaps = 0
        self._last_slave_ctr: int | None = None
        self.max_cto = 8
        self.max_dto = 8
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._rx_loop, daemon=True, name="xcp-master")
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1.0)
        self.sock.close()

    # -------------------------------------------------------------- transport
    def _rx_loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, _ = self.sock.recvfrom(65535)
            except (TimeoutError, OSError):
                continue
            t = time.monotonic()
            pos = 0
            while pos + 4 <= len(data):
                length, ctr = X.ETH_HEADER.unpack_from(data, pos)
                pkt = data[pos + 4 : pos + 4 + length]
                pos += 4 + length
                if self._last_slave_ctr is not None and ctr != (self._last_slave_ctr + 1) & 0xFFFF:
                    self.slave_ctr_gaps += 1
                self._last_slave_ctr = ctr
                if pkt and pkt[0] >= X.PID_SERV:
                    if pkt[0] in (X.PID_RES, X.PID_ERR):
                        self._res.put(pkt)
                    continue
                self._on_dto(pkt, t)

    def _on_dto(self, pkt: bytes, t: float) -> None:
        self.dto_received += 1
        entry = self._pid_map.get(pkt[0])
        if entry is None:
            self.unknown_dto += 1
            return
        cfg, has_ts = entry
        pos = 1
        ts = None
        if has_ts:
            ts = int.from_bytes(pkt[1:5], "little")
            pos = 5
        values = {}
        for s in cfg.signals:
            values[s.name] = struct.unpack_from(s.fmt, pkt, pos)[0]
            pos += s.size
        cfg.samples.append(DaqSample(pkt[0], t, ts, values))

    def command(self, *payload: int | bytes) -> bytes:
        pkt = b"".join(bytes([p]) if isinstance(p, int) else p for p in payload)
        while not self._res.empty():
            self._res.get_nowait()
        frame = X.ETH_HEADER.pack(len(pkt), self.ctr & 0xFFFF) + pkt
        self.ctr += 1
        self.sock.sendto(frame, self.addr)
        try:
            res = self._res.get(timeout=self.timeout)
        except queue.Empty:
            raise TimeoutError(f"no XCP response to command {pkt[0]:#04x}") from None
        if res[0] == X.PID_ERR:
            raise XcpError(res[1])
        return res[1:]

    # --------------------------------------------------------------- standard
    def connect(self) -> dict:
        r = self.command(X.CONNECT, 0x00)
        self.max_cto = r[2]
        self.max_dto = int.from_bytes(r[3:5], "little")
        return {
            "resource": r[0],
            "comm_mode_basic": r[1],
            "max_cto": self.max_cto,
            "max_dto": self.max_dto,
            "protocol_layer_version": r[5],
            "transport_layer_version": r[6],
        }

    def disconnect(self) -> None:
        self.command(X.DISCONNECT)

    def get_status(self) -> dict:
        r = self.command(X.GET_STATUS)
        return {"session_status": r[0], "resource_protection": r[1]}

    def synch(self) -> int:
        try:
            self.command(X.SYNCH)
        except XcpError as e:
            return e.code
        raise AssertionError("SYNCH must answer ERR_CMD_SYNCH")

    def short_upload(self, addr: int, n: int) -> bytes:
        return self.command(X.SHORT_UPLOAD, n, 0x00, 0x00, addr.to_bytes(4, "little"))[:n]

    def set_mta(self, addr: int) -> None:
        self.command(X.SET_MTA, 0x00, 0x00, 0x00, addr.to_bytes(4, "little"))

    def upload(self, n: int) -> bytes:
        out = b""
        while n > 0:
            k = min(n, self.max_cto - 1)
            out += self.command(X.UPLOAD, k)[:k]
            n -= k
        return out

    def download(self, data: bytes) -> None:
        step = self.max_cto - 2
        for i in range(0, len(data), step):
            chunk = data[i : i + step]
            self.command(X.DOWNLOAD, len(chunk), chunk)

    def read(self, sig: Signal) -> float:
        return struct.unpack(sig.fmt, self.short_upload(sig.addr, sig.size))[0]

    def write(self, sig: Signal, value: float) -> None:
        self.set_mta(sig.addr)
        self.download(struct.pack(sig.fmt, value))

    # -------------------------------------------------------------------- DAQ
    def setup_daq(self, configs: list[DaqConfig], timestamps: bool = True) -> None:
        """Dynamic DAQ: one ODT per list (signals must fit MAX_DTO)."""
        self.command(X.FREE_DAQ)
        self.command(X.ALLOC_DAQ, 0x00, len(configs).to_bytes(2, "little"))
        for i, _ in enumerate(configs):
            self.command(X.ALLOC_ODT, 0x00, i.to_bytes(2, "little"), 1)
        for i, cfg in enumerate(configs):
            self.command(X.ALLOC_ODT_ENTRY, 0x00, i.to_bytes(2, "little"), 0, len(cfg.signals))
        self._pid_map.clear()
        for i, cfg in enumerate(configs):
            self.command(X.SET_DAQ_PTR, 0x00, i.to_bytes(2, "little"), 0, 0)
            for s in cfg.signals:
                self.command(X.WRITE_DAQ, 0xFF, s.size, 0x00, s.addr.to_bytes(4, "little"))
            mode = X.DAQ_MODE_TIMESTAMP if timestamps else 0
            self.command(
                X.SET_DAQ_LIST_MODE,
                mode,
                i.to_bytes(2, "little"),
                cfg.event.to_bytes(2, "little"),
                cfg.prescaler,
                0x00,
            )
            first_pid = self.command(X.START_STOP_DAQ_LIST, 0x02, i.to_bytes(2, "little"))[0]
            self._pid_map[first_pid] = (cfg, timestamps)
        self.daq = configs

    def start_daq(self) -> None:
        self.command(X.START_STOP_SYNCH, 0x01)

    def stop_daq(self) -> None:
        self.command(X.START_STOP_SYNCH, 0x00)
