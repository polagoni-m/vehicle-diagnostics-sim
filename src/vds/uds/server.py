"""Transport-independent UDS (ISO 14229-1) server for one simulated ECU.

Requests arrive through :meth:`UdsServer.submit` (from ISO-TP or the DoIP gateway) and are
processed one at a time on a worker thread; responses go out through the ``send`` callback.
Long-running requests (routines with ``duration_ms`` above P2server) first answer
NRC 0x78 responsePending within P2server, repeat it before P2*server would expire, and
then send the final response.
"""

from __future__ import annotations

import queue
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ..dtc import ALL_GROUPS, STATUS_AVAILABILITY_MASK
from ..ecus.base import Ecu, RoutineError
from .constants import (
    DEFAULT_SESSION,
    EXTENDED_SESSION,
    FUNCTIONAL_SUPPRESSED_NRCS,
    NRC,
    PROGRAMMING_SESSION,
    demo_key,
)

SPRMIB = 0x80
SECURITY_LEVELS = {0x01}  # requestSeed sub-function values supported


class NegativeResponse(Exception):
    def __init__(self, nrc: int):
        super().__init__(f"NRC {nrc:#04x}")
        self.nrc = nrc


@dataclass
class UdsTiming:
    p2: float = 0.050  # P2server_max
    p2_star: float = 5.0  # P2*server_max
    s3: float = 5.0  # S3server
    security_delay: float = 10.0  # delay after exceeded attempts
    max_attempts: int = 3


@dataclass
class _Pending:
    duration: float
    finish: Callable[[], bytes]


@dataclass
class ServerStats:
    requests: int = 0
    positive: int = 0
    negative: dict[int, int] = field(default_factory=dict)
    pending_sent: int = 0
    s3_timeouts: int = 0


# services available per session (anything else -> NRC 0x7F)
_SESSION_SERVICES = {
    DEFAULT_SESSION: {0x10, 0x11, 0x14, 0x19, 0x22, 0x3E},
    EXTENDED_SESSION: {0x10, 0x11, 0x14, 0x19, 0x22, 0x27, 0x2E, 0x31, 0x3E, 0x85},
    PROGRAMMING_SESSION: {0x10, 0x11, 0x22, 0x27, 0x31, 0x3E},
}


class UdsServer:
    def __init__(
        self,
        ecu: Ecu,
        send: Callable[[bytes], None] | None = None,
        timing: UdsTiming | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.ecu = ecu
        self.send = send or (lambda data: None)
        self.t = timing or UdsTiming()
        self.rng = rng or random.Random(ecu.defn.logical_address)
        self.session = DEFAULT_SESSION
        self.unlocked = 0
        self._seed: tuple[int, bytes] | None = None
        self.failed_attempts = 0
        self.delay_until = 0.0
        self.last_activity = time.monotonic()
        self.stats = ServerStats()
        self.events: list[tuple[float, str]] = []
        self._q: queue.Queue[tuple[bytes, bool, float]] = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.services: dict[int, Callable[[bytes, bool], bytes | None | _Pending]] = {
            0x10: self._session_control,
            0x11: self._ecu_reset,
            0x14: self._clear_dtc,
            0x19: self._read_dtc_info,
            0x22: self._read_did,
            0x27: self._security_access,
            0x2E: self._write_did,
            0x31: self._routine_control,
            0x3E: self._tester_present,
            0x85: self._control_dtc_setting,
        }

    # ---------------------------------------------------------------- runtime
    def start(self) -> UdsServer:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name=f"uds-{self.ecu.key}", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def submit(self, data: bytes, functional: bool = False) -> None:
        self._q.put((bytes(data), functional, time.monotonic()))

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data, functional, t_rx = self._q.get(timeout=0.005)
            except queue.Empty:
                self.check_s3()
                continue
            resp = self.process(data, functional, t_rx)
            if resp is not None:
                self.send(resp)

    def check_s3(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        if self.session != DEFAULT_SESSION and now - self.last_activity > self.t.s3:
            self.events.append((now, "s3_timeout"))
            self.stats.s3_timeouts += 1
            self._enter_session(DEFAULT_SESSION)

    def _enter_session(self, session: int) -> None:
        self.session = session
        self.unlocked = 0
        self._seed = None
        if session == DEFAULT_SESSION:
            self.ecu.dtc.setting_enabled = True
        with self.ecu.lock:
            self.ecu.v["active_session"] = session

    # ------------------------------------------------------------- processing
    def process(self, req: bytes, functional: bool = False, t_rx: float | None = None) -> bytes | None:
        """Handle one request; returns the final response (or None if suppressed)."""
        t_rx = time.monotonic() if t_rx is None else t_rx
        self.check_s3(t_rx)
        self.last_activity = t_rx
        self.stats.requests += 1
        if not req:
            return None
        sid = req[0]
        try:
            handler = self.services.get(sid)
            if handler is None:
                raise NegativeResponse(NRC.SERVICE_NOT_SUPPORTED)
            if sid not in _SESSION_SERVICES[self.session]:
                raise NegativeResponse(NRC.SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION)
            result = handler(req, functional)
            if isinstance(result, _Pending):
                result = self._run_pending(sid, result, t_rx)
                self.last_activity = time.monotonic()
                self.stats.positive += 1
                return result  # after 0x78 the final response is always sent
        except NegativeResponse as e:
            self.last_activity = time.monotonic()
            self.stats.negative[e.nrc] = self.stats.negative.get(e.nrc, 0) + 1
            if functional and e.nrc in FUNCTIONAL_SUPPRESSED_NRCS:
                return None
            return bytes([0x7F, sid, e.nrc])
        self.last_activity = time.monotonic()
        self.stats.positive += 1
        return result

    def _run_pending(self, sid: int, pending: _Pending, t_rx: float) -> bytes:
        done = t_rx + pending.duration
        while True:
            self.send(bytes([0x7F, sid, NRC.RESPONSE_PENDING]))
            self.stats.pending_sent += 1
            next_pending = time.monotonic() + 0.8 * self.t.p2_star
            remaining = done - time.monotonic()
            if remaining <= 0:
                break
            if time.monotonic() + remaining <= next_pending:
                time.sleep(remaining)
                break
            time.sleep(max(0.0, next_pending - time.monotonic()))
        try:
            return pending.finish()
        except NegativeResponse as e:
            return bytes([0x7F, sid, e.nrc])

    @staticmethod
    def _sub(req: bytes, min_len: int = 2) -> tuple[int, bool]:
        if len(req) < min_len:
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        return req[1] & 0x7F, bool(req[1] & SPRMIB)

    # --------------------------------------------------------------- services
    def _session_control(self, req: bytes, functional: bool) -> bytes | None:
        sub, suppress = self._sub(req)
        if len(req) != 2:
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        if sub not in (DEFAULT_SESSION, PROGRAMMING_SESSION, EXTENDED_SESSION):
            raise NegativeResponse(NRC.SUBFUNCTION_NOT_SUPPORTED)
        if sub == PROGRAMMING_SESSION and self.session != EXTENDED_SESSION:
            raise NegativeResponse(NRC.SUBFUNCTION_NOT_SUPPORTED_IN_ACTIVE_SESSION)
        self._enter_session(sub)
        if suppress:
            return None
        p2 = round(self.t.p2 * 1000)
        p2s = round(self.t.p2_star * 100)
        return bytes([0x50, sub, p2 >> 8, p2 & 0xFF, p2s >> 8, p2s & 0xFF])

    def _ecu_reset(self, req: bytes, functional: bool) -> bytes | None:
        sub, suppress = self._sub(req)
        if len(req) != 2:
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        if sub not in (0x01, 0x03):
            raise NegativeResponse(NRC.SUBFUNCTION_NOT_SUPPORTED)
        self._enter_session(DEFAULT_SESSION)
        self.ecu.on_reset()
        self.events.append((time.monotonic(), f"reset_{sub:02x}"))
        return None if suppress else bytes([0x51, sub])

    def _security_access(self, req: bytes, functional: bool) -> bytes | None:
        sub, suppress = self._sub(req)
        now = time.monotonic()
        if sub % 2 == 1:  # requestSeed
            if sub not in SECURITY_LEVELS:
                raise NegativeResponse(NRC.SUBFUNCTION_NOT_SUPPORTED)
            if len(req) != 2:
                raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
            if now < self.delay_until:
                raise NegativeResponse(NRC.REQUIRED_TIME_DELAY_NOT_EXPIRED)
            if self.unlocked == sub:
                return bytes([0x67, sub, 0, 0, 0, 0])
            seed = b"\x00\x00\x00\x00"
            while seed == b"\x00\x00\x00\x00":
                seed = self.rng.getrandbits(32).to_bytes(4, "big")
            self._seed = (sub, seed)
            return bytes([0x67, sub]) + seed
        level = sub - 1
        if level not in SECURITY_LEVELS:
            raise NegativeResponse(NRC.SUBFUNCTION_NOT_SUPPORTED)
        if len(req) != 6:
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        if self._seed is None or self._seed[0] != level:
            raise NegativeResponse(NRC.REQUEST_SEQUENCE_ERROR)
        expected = demo_key(self._seed[1], level)
        self._seed = None
        if req[2:6] != expected:
            self.failed_attempts += 1
            if self.failed_attempts >= self.t.max_attempts:
                self.failed_attempts = 0
                self.delay_until = now + self.t.security_delay
                self.events.append((now, "security_lockout"))
                raise NegativeResponse(NRC.EXCEEDED_NUMBER_OF_ATTEMPTS)
            raise NegativeResponse(NRC.INVALID_KEY)
        self.failed_attempts = 0
        self.unlocked = level
        return None if suppress else bytes([0x67, sub])

    def _read_did(self, req: bytes, functional: bool) -> bytes:
        if len(req) < 3 or (len(req) - 1) % 2:
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        out = bytearray([0x62])
        found = 0
        for i in range(1, len(req), 2):
            did = int.from_bytes(req[i : i + 2], "big")
            if did not in self.ecu.defn.dids:
                continue  # ISO 14229-1: skip unsupported DIDs, NRC only if none supported
            out += did.to_bytes(2, "big") + self.ecu.read_did(did)
            found += 1
        if not found:
            raise NegativeResponse(NRC.REQUEST_OUT_OF_RANGE)
        if len(out) > 4095:
            raise NegativeResponse(NRC.RESPONSE_TOO_LONG)
        return bytes(out)

    def _write_did(self, req: bytes, functional: bool) -> bytes:
        if len(req) < 4:
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        did = int.from_bytes(req[1:3], "big")
        d = self.ecu.defn.dids.get(did)
        if d is None or not d.writable:
            raise NegativeResponse(NRC.REQUEST_OUT_OF_RANGE)
        if d.write_security and self.unlocked != d.write_security:
            raise NegativeResponse(NRC.SECURITY_ACCESS_DENIED)
        if len(req) - 3 != d.size:  # total length is checked after security (ISO 14229-1 NRC order)
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        if not self.ecu.write_did(did, req[3:]):
            raise NegativeResponse(NRC.REQUEST_OUT_OF_RANGE)
        return bytes([0x6E]) + req[1:3]

    def _read_dtc_info(self, req: bytes, functional: bool) -> bytes:
        if len(req) < 2:
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        sub = req[1] & 0x7F
        dtc = self.ecu.dtc
        if sub in (0x01, 0x02):
            if len(req) != 3:
                raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
            hits = dtc.by_mask(req[2])
            if sub == 0x01:
                n = len(hits)
                return bytes([0x59, 0x01, STATUS_AVAILABILITY_MASK, 0x01, n >> 8, n & 0xFF])
            out = bytearray([0x59, 0x02, STATUS_AVAILABILITY_MASK])
            for code, status in hits:
                out += code.to_bytes(3, "big") + bytes([status])
            return bytes(out)
        if sub in (0x04, 0x06):
            if len(req) != 6:
                raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
            code = int.from_bytes(req[2:5], "big")
            rec = req[5]
            if code not in dtc.records:
                raise NegativeResponse(NRC.REQUEST_OUT_OF_RANGE)
            out = bytearray([0x59, sub]) + code.to_bytes(3, "big") + bytes([dtc.status(code)])
            if sub == 0x04:
                if rec not in (0x01, 0x02, 0xFF):
                    raise NegativeResponse(NRC.REQUEST_OUT_OF_RANGE)
                for num, snap in dtc.snapshot(code, rec).items():
                    out += bytes([num, len(snap)])
                    for did, data in snap.items():
                        out += did.to_bytes(2, "big") + data
            else:
                if rec not in (0x01, 0x02, 0x03, 0xFF):
                    raise NegativeResponse(NRC.REQUEST_OUT_OF_RANGE)
                for num, data in dtc.extended_data(code, rec).items():
                    out += bytes([num]) + data
            return bytes(out)
        raise NegativeResponse(NRC.SUBFUNCTION_NOT_SUPPORTED)

    def _clear_dtc(self, req: bytes, functional: bool) -> bytes:
        if len(req) != 4:
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        group = int.from_bytes(req[1:4], "big")
        if not self.ecu.dtc.clear(group if group != ALL_GROUPS else ALL_GROUPS):
            raise NegativeResponse(NRC.REQUEST_OUT_OF_RANGE)
        return b"\x54"

    def _routine_control(self, req: bytes, functional: bool) -> bytes | None | _Pending:
        sub, suppress = self._sub(req, 4)
        rid = int.from_bytes(req[2:4], "big")
        r = self.ecu.defn.routines.get(rid)
        if sub not in (0x01, 0x02, 0x03):
            raise NegativeResponse(NRC.SUBFUNCTION_NOT_SUPPORTED)
        if r is None:
            raise NegativeResponse(NRC.REQUEST_OUT_OF_RANGE)
        if r.session == EXTENDED_SESSION and self.session == DEFAULT_SESSION:
            raise NegativeResponse(NRC.SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION)
        if r.security and self.unlocked != r.security:
            raise NegativeResponse(NRC.SECURITY_ACCESS_DENIED)
        head = bytes([0x71, sub]) + req[2:4]
        if sub == 0x03:
            res = self.ecu.routine_results.get(rid)
            if res is None:
                raise NegativeResponse(NRC.REQUEST_SEQUENCE_ERROR)
            return head + res
        if sub == 0x02:
            try:
                self.ecu.routine_stop(rid)
            except RoutineError as e:
                raise NegativeResponse(e.nrc) from None
            return None if suppress else head

        def finish() -> bytes:
            try:
                res = self.ecu.routine_start(rid, req[4:])
            except RoutineError as e:
                raise NegativeResponse(e.nrc) from None
            return head + bytes([0x00]) + res

        duration = r.duration_ms / 1000.0
        if duration >= self.t.p2 * 0.5:
            return _Pending(duration, finish)
        if duration:
            time.sleep(duration)
        resp = finish()
        return None if suppress else resp

    def _tester_present(self, req: bytes, functional: bool) -> bytes | None:
        sub, suppress = self._sub(req)
        if len(req) != 2:
            raise NegativeResponse(NRC.INCORRECT_MESSAGE_LENGTH)
        if sub != 0x00:
            raise NegativeResponse(NRC.SUBFUNCTION_NOT_SUPPORTED)
        return None if suppress else b"\x7e\x00"

    def _control_dtc_setting(self, req: bytes, functional: bool) -> bytes | None:
        sub, suppress = self._sub(req)
        if sub not in (0x01, 0x02):
            raise NegativeResponse(NRC.SUBFUNCTION_NOT_SUPPORTED)
        self.ecu.dtc.setting_enabled = sub == 0x01
        return None if suppress else bytes([0xC5, sub])
