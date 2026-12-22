"""XCP-on-Ethernet (UDP) slave exposing the inverter memory image.

Implements the standard commands needed for measurement and calibration: CONNECT,
DISCONNECT, GET_STATUS, SYNCH, GET_COMM_MODE_INFO, SET_MTA, UPLOAD, SHORT_UPLOAD, DOWNLOAD
and dynamic DAQ (FREE/ALLOC_DAQ, ALLOC_ODT, ALLOC_ODT_ENTRY, SET_DAQ_PTR, WRITE_DAQ,
SET_DAQ_LIST_MODE, START_STOP_DAQ_LIST, START_STOP_SYNCH, GET_DAQ_CLOCK,
GET_DAQ_PROCESSOR_INFO, GET_DAQ_RESOLUTION_INFO, GET_DAQ_EVENT_INFO).

DTOs use absolute ODT numbers as PID; the first ODT of a list carries a 4-byte timestamp
in microseconds when the list was configured with the TIMESTAMP mode bit.
Event channels: 0 = 10 ms, 1 = 100 ms (sampled by a scheduler thread on the host clock).
"""

from __future__ import annotations

import socket
import struct
import threading
import time
from dataclasses import dataclass, field

from ..ecus.inverter import Inverter
from . import constants as X

MAX_CTO = 0xFF
MAX_DTO = 1024
EVENTS = [("10ms", 0.010, 10), ("100ms", 0.100, 100)]  # name, period, cycle in ms


class _XcpErr(Exception):
    def __init__(self, code: int):
        self.code = code


@dataclass
class DaqList:
    odts: list[list[tuple[int, int]]] = field(default_factory=list)  # [(addr, size)]
    event: int = 0
    prescaler: int = 1
    mode: int = 0
    selected: bool = False
    running: bool = False
    first_pid: int = 0
    counter: int = 0


class XcpSlave:
    def __init__(self, inverter: Inverter, host: str = "127.0.0.1", port: int = 0) -> None:
        self.ecu = inverter
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(0.02)
        self.port = self.sock.getsockname()[1]
        self.master: tuple | None = None
        self.connected = False
        self.mta = 0
        self.ctr = 0
        self.daq: list[DaqList] = []
        self.ptr: tuple[int, int, int] | None = None
        self.daq_state = "free"  # free -> daq -> odt -> entry
        self.t0 = time.perf_counter()
        self.lock = threading.RLock()
        self.dto_sent = 0
        self.tx_lock = threading.Lock()
        self._stop = threading.Event()
        self._threads = [
            threading.Thread(target=self._rx_loop, daemon=True, name="xcp-rx"),
            threading.Thread(target=self._daq_loop, daemon=True, name="xcp-daq"),
        ]

    def start(self) -> XcpSlave:
        for t in self._threads:
            t.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=1.0)
        self.sock.close()

    # -------------------------------------------------------------- transport
    def _send(self, packet: bytes) -> None:
        if self.master is None:
            return
        with self.tx_lock:
            frame = X.ETH_HEADER.pack(len(packet), self.ctr & 0xFFFF) + packet
            self.ctr += 1
            try:
                self.sock.sendto(frame, self.master)
            except OSError:
                pass

    def _rx_loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except (TimeoutError, OSError):
                continue
            pos = 0
            while pos + 4 <= len(data):  # several XCP packets may share one datagram
                length, _ctr = X.ETH_HEADER.unpack_from(data, pos)
                pkt = data[pos + 4 : pos + 4 + length]
                pos += 4 + length
                if not pkt:
                    continue
                if not self.connected and pkt[0] != X.CONNECT:
                    continue  # a disconnected slave only reacts to CONNECT
                if pkt[0] == X.CONNECT:
                    self.master = addr
                elif addr != self.master:
                    continue
                with self.lock:
                    try:
                        resp = self.handle(pkt)
                    except _XcpErr as e:
                        resp = bytes([X.PID_ERR, e.code])
                    except (IndexError, struct.error):
                        resp = bytes([X.PID_ERR, X.ERR_CMD_SYNTAX])
                if resp is not None:
                    self._send(resp)

    def timestamp_us(self) -> int:
        return int((time.perf_counter() - self.t0) * 1e6) & 0xFFFFFFFF

    # --------------------------------------------------------------- commands
    def handle(self, p: bytes) -> bytes | None:
        cmd = p[0]
        ok = bytes([X.PID_RES])
        if cmd == X.CONNECT:
            self.connected = True
            res = X.RES_CAL_PAG | X.RES_DAQ
            return ok + bytes([res, 0x00, MAX_CTO]) + MAX_DTO.to_bytes(2, "little") + b"\x01\x01"
        if cmd == X.DISCONNECT:
            self._stop_all_daq()
            self.connected = False
            return ok
        if cmd == X.GET_STATUS:
            ss = X.SS_DAQ_RUNNING if any(d.running for d in self.daq) else 0
            return ok + bytes([ss, 0x00, 0x00, 0x00, 0x00])
        if cmd == X.SYNCH:
            return bytes([X.PID_ERR, X.ERR_CMD_SYNCH])
        if cmd == X.GET_COMM_MODE_INFO:
            return ok + bytes([0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x10])
        if cmd == X.SET_MTA:
            self.mta = int.from_bytes(p[4:8], "little")
            return ok
        if cmd == X.UPLOAD:
            n = p[1]
            if n > MAX_CTO - 1:
                raise _XcpErr(X.ERR_OUT_OF_RANGE)
            data = self._read(self.mta, n)
            self.mta += n
            return ok + data
        if cmd == X.SHORT_UPLOAD:
            n = p[1]
            if n > MAX_CTO - 1:
                raise _XcpErr(X.ERR_OUT_OF_RANGE)
            addr = int.from_bytes(p[4:8], "little")
            data = self._read(addr, n)
            self.mta = addr + n
            return ok + data
        if cmd == X.DOWNLOAD:
            n = p[1]
            data = p[2 : 2 + n]
            if len(data) != n:
                raise _XcpErr(X.ERR_CMD_SYNTAX)
            try:
                self.ecu.write_mem(self.mta, data)
            except PermissionError:
                raise _XcpErr(X.ERR_WRITE_PROTECTED) from None
            self.mta += n
            return ok
        return self._daq_cmd(cmd, p)

    def _read(self, addr: int, n: int) -> bytes:
        try:
            return self.ecu.read_mem(addr, n)
        except IndexError:
            raise _XcpErr(X.ERR_OUT_OF_RANGE) from None

    # -------------------------------------------------------------------- DAQ
    def _daq_cmd(self, cmd: int, p: bytes) -> bytes:
        ok = bytes([X.PID_RES])
        if cmd == X.GET_DAQ_PROCESSOR_INFO:
            props = 0x01 | 0x10  # dynamic config, timestamps supported
            return (
                ok
                + bytes([props])
                + (8).to_bytes(2, "little")
                + len(EVENTS).to_bytes(2, "little")
                + b"\x00\x00"
            )
        if cmd == X.GET_DAQ_RESOLUTION_INFO:
            ts_mode = 0x04 | 0x30  # 4-byte timestamp, unit 1 us
            return ok + bytes([1, 0xFF, 1, 0xFF, ts_mode]) + (1).to_bytes(2, "little")
        if cmd == X.GET_DAQ_EVENT_INFO:
            ev = int.from_bytes(p[2:4], "little")
            if ev >= len(EVENTS):
                raise _XcpErr(X.ERR_OUT_OF_RANGE)
            name, _, cycle = EVENTS[ev]
            return ok + bytes([0x04, 0xFF, len(name), cycle, 0x06, 0x00])  # DAQ, unit 1 ms
        if cmd == X.GET_DAQ_CLOCK:
            return ok + b"\x00\x00\x00" + self.timestamp_us().to_bytes(4, "little")
        if cmd == X.FREE_DAQ:
            self._stop_all_daq()
            self.daq = []
            self.daq_state = "free"
            return ok
        if cmd == X.ALLOC_DAQ:
            if self.daq_state != "free" or self.daq:
                raise _XcpErr(X.ERR_SEQUENCE)
            self.daq = [DaqList() for _ in range(int.from_bytes(p[2:4], "little"))]
            self.daq_state = "daq"
            return ok
        if cmd == X.ALLOC_ODT:
            if self.daq_state not in ("daq", "odt"):
                raise _XcpErr(X.ERR_SEQUENCE)
            d = self._list(p[2:4])
            d.odts = [[] for _ in range(p[4])]
            self.daq_state = "odt"
            return ok
        if cmd == X.ALLOC_ODT_ENTRY:
            if self.daq_state not in ("odt", "entry"):
                raise _XcpErr(X.ERR_SEQUENCE)
            d = self._list(p[2:4])
            if p[4] >= len(d.odts):
                raise _XcpErr(X.ERR_OUT_OF_RANGE)
            d.odts[p[4]] = [(0, 0)] * p[5]
            self.daq_state = "entry"
            return ok
        if cmd == X.SET_DAQ_PTR:
            d = self._list(p[2:4])
            odt, entry = p[4], p[5]
            if odt >= len(d.odts) or entry >= len(d.odts[odt]):
                raise _XcpErr(X.ERR_OUT_OF_RANGE)
            self.ptr = (int.from_bytes(p[2:4], "little"), odt, entry)
            return ok
        if cmd == X.WRITE_DAQ:
            if self.ptr is None:
                raise _XcpErr(X.ERR_SEQUENCE)
            size = p[2]
            addr = int.from_bytes(p[4:8], "little")
            self._read(addr, size)  # validates the address range
            li, odt, entry = self.ptr
            d = self.daq[li]
            if entry >= len(d.odts[odt]):
                raise _XcpErr(X.ERR_OUT_OF_RANGE)
            others = sum(s for i, (_, s) in enumerate(d.odts[odt]) if i != entry)
            if others + size + 1 + (4 if odt == 0 else 0) > MAX_DTO:
                raise _XcpErr(X.ERR_DAQ_CONFIG)  # the rejected entry is not stored
            d.odts[odt][entry] = (addr, size)
            self.ptr = (li, odt, entry + 1)
            return ok
        if cmd == X.SET_DAQ_LIST_MODE:
            d = self._list(p[2:4])
            ev = int.from_bytes(p[4:6], "little")
            if ev >= len(EVENTS):
                raise _XcpErr(X.ERR_OUT_OF_RANGE)
            d.mode, d.event, d.prescaler = p[1], ev, max(1, p[6])
            return ok
        if cmd == X.START_STOP_DAQ_LIST:
            li = int.from_bytes(p[2:4], "little")
            d = self._list(p[2:4])
            d.first_pid = sum(len(x.odts) for x in self.daq[:li])
            if p[1] == 0:
                d.running = False
            elif p[1] == 1:
                d.running, d.counter = True, 0
            elif p[1] == 2:
                d.selected = True
            else:
                raise _XcpErr(X.ERR_MODE_NOT_VALID)
            return ok + bytes([d.first_pid])
        if cmd == X.START_STOP_SYNCH:
            mode = p[1]
            for d in self.daq:
                if mode == 0:
                    d.running = False
                elif d.selected:
                    d.running = mode == 1
                    d.counter = 0
                    d.selected = False
            return ok
        raise _XcpErr(X.ERR_CMD_UNKNOWN)

    def _list(self, raw: bytes) -> DaqList:
        li = int.from_bytes(raw, "little")
        if li >= len(self.daq):
            raise _XcpErr(X.ERR_OUT_OF_RANGE)
        return self.daq[li]

    def _stop_all_daq(self) -> None:
        for d in self.daq:
            d.running = False

    def _daq_loop(self) -> None:
        period = [e[1] for e in EVENTS]
        nxt = [time.perf_counter() + p for p in period]
        while not self._stop.is_set():
            now = time.perf_counter()
            i = min(range(len(nxt)), key=nxt.__getitem__)
            if nxt[i] > now:
                time.sleep(min(nxt[i] - now, 0.02))
                continue
            nxt[i] += period[i]
            if nxt[i] < now:  # overrun: skip missed cycles
                nxt[i] = now + period[i]
            self._fire_event(i)

    def _fire_event(self, ev: int) -> None:
        with self.lock:
            lists = [d for d in self.daq if d.running and d.event == ev]
            packets = []
            ts = self.timestamp_us()
            for d in lists:
                d.counter += 1
                if d.counter % d.prescaler:
                    continue
                for k, odt in enumerate(d.odts):
                    pkt = bytearray([d.first_pid + k])
                    if k == 0 and d.mode & X.DAQ_MODE_TIMESTAMP:
                        pkt += ts.to_bytes(4, "little")
                    for addr, size in odt:
                        pkt += self.ecu.read_mem(addr, size)
                    packets.append(bytes(pkt))
        for pkt in packets:
            self._send(pkt)
            self.dto_sent += 1
