"""UDS tester (client) usable over any transport with ``send(bytes)`` and ``recv(timeout)``.

Handles responsePending (NRC 0x78) by switching from P2client to P2*client, parses the
ReadDTCInformation / DID responses using the diagnostic description, and records per-request
timing so test cases can assert on it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Protocol

from ..description import EcuDef
from .constants import NRC, demo_key


class Transport(Protocol):
    def send(self, data: bytes) -> None: ...

    def recv(self, timeout: float | None = None) -> bytes | None: ...


class UdsTimeout(Exception):
    pass


class NegativeResponseError(Exception):
    def __init__(self, sid: int, nrc: int, response: Response):
        super().__init__(f"service {sid:#04x} NRC {nrc:#04x} ({_nrc_name(nrc)})")
        self.sid = sid
        self.nrc = nrc
        self.response = response


def _nrc_name(nrc: int) -> str:
    try:
        return NRC(nrc).name
    except ValueError:
        return "UNKNOWN"


@dataclass
class Response:
    data: bytes
    elapsed: float  # request sent -> final response
    pending: int = 0  # number of 0x78 received
    first_pending_after: float | None = None
    raw: list[tuple[float, bytes]] = field(default_factory=list)

    @property
    def positive(self) -> bool:
        return bool(self.data) and self.data[0] != 0x7F

    @property
    def nrc(self) -> int | None:
        return None if self.positive else self.data[2]


class UdsClient:
    def __init__(
        self,
        transport: Transport,
        ecu: EcuDef | None = None,
        p2_client: float = 0.150,
        p2_star_client: float = 5.5,
    ) -> None:
        self.tp = transport
        self.ecu = ecu
        self.p2 = p2_client
        self.p2_star = p2_star_client
        self.history: list[Response] = []

    # ------------------------------------------------------------------- core
    def _flush(self) -> None:
        while self.tp.recv(0) is not None:
            pass

    def request(self, data: bytes, check: bool = True, expect_response: bool = True) -> Response | None:
        self._flush()
        t0 = time.monotonic()
        self.tp.send(bytes(data))
        if not expect_response:
            late = self.tp.recv(self.p2)
            if late is not None:
                raise AssertionError(f"unexpected response {late.hex()} to suppressed request")
            return None
        timeout = self.p2
        resp = Response(b"", 0.0)
        while True:
            msg = self.tp.recv(timeout)
            now = time.monotonic()
            if msg is None:
                raise UdsTimeout(f"no response to {bytes(data[:3]).hex()} within {timeout:.3f} s")
            resp.raw.append((now - t0, msg))
            if len(msg) >= 3 and msg[0] == 0x7F and msg[1] == data[0] and msg[2] == NRC.RESPONSE_PENDING:
                resp.pending += 1
                if resp.first_pending_after is None:
                    resp.first_pending_after = now - t0
                timeout = self.p2_star
                continue
            if msg[0] not in (0x7F, data[0] + 0x40) or (msg[0] == 0x7F and msg[1] != data[0]):
                continue  # stray frame from another request
            resp.data = msg
            resp.elapsed = now - t0
            break
        self.history.append(resp)
        if check and not resp.positive:
            raise NegativeResponseError(data[0], resp.data[2], resp)
        return resp

    # ------------------------------------------------------------ convenience
    def session(self, sub: int) -> Response:
        return self.request(bytes([0x10, sub]))

    def tester_present(self, suppress: bool = False) -> Response | None:
        return self.request(bytes([0x3E, 0x80 if suppress else 0x00]), expect_response=not suppress)

    def unlock(self, level: int = 0x01, key_fn=demo_key) -> Response:
        seed = self.request(bytes([0x27, level])).data[2:]
        if seed == b"\x00" * len(seed):
            return self.history[-1]
        return self.request(bytes([0x27, level + 1]) + key_fn(seed, level))

    def read_did_raw(self, did: int) -> bytes:
        data = self.request(bytes([0x22]) + did.to_bytes(2, "big")).data
        assert data[1:3] == did.to_bytes(2, "big")
        return data[3:]

    def read_did(self, did: int):
        assert self.ecu is not None, "description needed to decode"
        return self.ecu.dids[did].decode(self.read_did_raw(did))

    def read_dids(self, *dids: int) -> dict[int, bytes]:
        assert self.ecu is not None
        data = self.request(bytes([0x22]) + b"".join(d.to_bytes(2, "big") for d in dids)).data
        out, i = {}, 1
        while i < len(data):
            did = int.from_bytes(data[i : i + 2], "big")
            size = self.ecu.dids[did].size
            out[did] = data[i + 2 : i + 2 + size]
            i += 2 + size
        return out

    def write_did(self, did: int, value) -> Response:
        payload = value if isinstance(value, bytes | bytearray) else self.ecu.dids[did].encode(value)
        return self.request(bytes([0x2E]) + did.to_bytes(2, "big") + bytes(payload))

    def dtc_count(self, mask: int) -> int:
        d = self.request(bytes([0x19, 0x01, mask])).data
        return (d[4] << 8) | d[5]

    def dtcs(self, mask: int) -> dict[int, int]:
        d = self.request(bytes([0x19, 0x02, mask])).data
        return {int.from_bytes(d[i : i + 3], "big"): d[i + 3] for i in range(3, len(d), 4)}

    def snapshot(self, code: int, record: int = 0xFF) -> tuple[int, dict[int, dict[int, bytes]]]:
        """Returns (status, {record: {did: data}}) parsed with the description's DID sizes."""
        d = self.request(bytes([0x19, 0x04]) + code.to_bytes(3, "big") + bytes([record])).data
        status, i, out = d[5], 6, {}
        while i < len(d):
            num, n = d[i], d[i + 1]
            i += 2
            recs: dict[int, bytes] = {}
            for _ in range(n):
                did = int.from_bytes(d[i : i + 2], "big")
                size = self.ecu.dids[did].size
                recs[did] = d[i + 2 : i + 2 + size]
                i += 2 + size
            out[num] = recs
        return status, out

    def extended_data(self, code: int, record: int = 0xFF) -> tuple[int, dict[int, int]]:
        d = self.request(bytes([0x19, 0x06]) + code.to_bytes(3, "big") + bytes([record])).data
        out = {}
        for i in range(6, len(d), 2):
            out[d[i]] = int.from_bytes(d[i + 1 : i + 2], "big", signed=d[i] == 0x03)
        return d[5], out

    def clear_dtc(self, group: int = 0xFFFFFF) -> Response:
        return self.request(bytes([0x14]) + group.to_bytes(3, "big"))

    def routine(self, sub: int, rid: int, option: bytes = b"") -> Response:
        return self.request(bytes([0x31, sub]) + rid.to_bytes(2, "big") + option)
