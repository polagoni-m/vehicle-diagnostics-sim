"""Load the ODX-like YAML diagnostic description and encode/decode DID values.

The YAML file (diag/ecu_description.yaml) drives the DID, DTC and routine tables
of every simulated ECU, so a test case and a server always agree on layouts.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "diag" / "ecu_description.yaml"

_FIXED = {"u8": ("B", 1), "u16": (">H", 2), "s16": (">h", 2), "u32": (">I", 4)}


@dataclass(frozen=True)
class DidDef:
    id: int
    name: str
    type: str
    length: int = 0
    count: int = 0
    scale: float = 1.0
    offset: float = 0.0
    unit: str = ""
    access: str = "read"
    write_security: int = 0

    @property
    def size(self) -> int:
        if self.type in _FIXED:
            return _FIXED[self.type][1]
        if self.type in ("ascii", "bytes"):
            return self.length
        if self.type == "u16_array":
            return 2 * self.count
        raise ValueError(f"unknown DID type {self.type}")

    @property
    def writable(self) -> bool:
        return "write" in self.access

    def _raw(self, phys: float) -> int:
        return int(round((phys - self.offset) / self.scale))

    def _phys(self, raw: int) -> float:
        value = raw * self.scale + self.offset
        return round(value, 6)

    def encode(self, value) -> bytes:
        """Physical value (or str/bytes/list) -> payload bytes."""
        if self.type == "ascii":
            data = str(value).encode("ascii")[: self.length]
            return data.ljust(self.length, b" ")
        if self.type == "bytes":
            data = bytes(value)
            if len(data) != self.length:
                raise ValueError(f"DID {self.id:#06x} expects {self.length} bytes")
            return data
        if self.type == "u16_array":
            values = list(value)
            if len(values) != self.count:
                raise ValueError(f"DID {self.id:#06x} expects {self.count} values")
            return b"".join(struct.pack(">H", _clamp(self._raw(v), 0, 0xFFFF)) for v in values)
        fmt, _ = _FIXED[self.type]
        lo, hi = {"u8": (0, 0xFF), "u16": (0, 0xFFFF), "s16": (-0x8000, 0x7FFF), "u32": (0, 0xFFFFFFFF)}[
            self.type
        ]
        return struct.pack(fmt, _clamp(self._raw(value), lo, hi))

    def decode(self, data: bytes):
        if len(data) != self.size:
            raise ValueError(f"DID {self.id:#06x}: got {len(data)} bytes, expected {self.size}")
        if self.type == "ascii":
            return data.decode("ascii").rstrip()
        if self.type == "bytes":
            return bytes(data)
        if self.type == "u16_array":
            return [self._phys(v) for (v,) in struct.iter_unpack(">H", data)]
        fmt, _ = _FIXED[self.type]
        return self._phys(struct.unpack(fmt, data)[0])


def _clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, v))


@dataclass(frozen=True)
class DtcDef:
    code: int
    name: str
    description: str
    debounce_threshold: int = 3
    confirm_cycles: int = 1
    aging_cycles: int = 3
    healing_cycles: int = 2
    warning_indicator: bool = False
    snapshot_dids: tuple[int, ...] = ()
    j1939_spn: int | None = None
    j1939_fmi: int | None = None


@dataclass(frozen=True)
class RoutineDef:
    id: int
    name: str
    duration_ms: int = 0
    session: int = 0x03
    security: int = 0x00


@dataclass
class EcuDef:
    key: str
    title: str
    logical_address: int
    request_id: int
    response_id: int
    dids: dict[int, DidDef] = field(default_factory=dict)
    dtcs: dict[int, DtcDef] = field(default_factory=dict)
    routines: dict[int, RoutineDef] = field(default_factory=dict)

    def did_by_name(self, name: str) -> DidDef:
        for d in self.dids.values():
            if d.name == name:
                return d
        raise KeyError(name)

    def dtc_by_name(self, name: str) -> DtcDef:
        for d in self.dtcs.values():
            if d.name == name:
                return d
        raise KeyError(name)


@dataclass
class Description:
    ecus: dict[str, EcuDef]
    network: dict


def _did(d: dict) -> DidDef:
    return DidDef(
        id=d["id"],
        name=d["name"],
        type=d["type"],
        length=d.get("length", 0),
        count=d.get("count", 0),
        scale=float(d.get("scale", 1.0)),
        offset=float(d.get("offset", 0.0)),
        unit=d.get("unit", ""),
        access=d.get("access", "read"),
        write_security=d.get("write_security", 0),
    )


def load(path: str | Path | None = None) -> Description:
    raw = yaml.safe_load(Path(path or DEFAULT_PATH).read_text())
    ecus: dict[str, EcuDef] = {}
    for key, e in raw["ecus"].items():
        ecu = EcuDef(
            key=key,
            title=e["title"],
            logical_address=e["logical_address"],
            request_id=e["can"]["request_id"],
            response_id=e["can"]["response_id"],
        )
        for d in list(e.get("dids", [])) + list(e.get("extra_dids", [])):
            dd = _did(d)
            if dd.id in ecu.dids:
                raise ValueError(f"duplicate DID {dd.id:#06x} in {key}")
            ecu.dids[dd.id] = dd
        for t in e.get("dtcs", []):
            j = t.get("j1939", {})
            ecu.dtcs[t["code"]] = DtcDef(
                code=t["code"],
                name=t["name"],
                description=t["description"],
                debounce_threshold=t.get("debounce", {}).get("threshold", 3),
                confirm_cycles=t.get("confirm_cycles", 1),
                aging_cycles=t.get("aging_cycles", 3),
                healing_cycles=t.get("healing_cycles", 2),
                warning_indicator=bool(t.get("warning_indicator", False)),
                snapshot_dids=tuple(t.get("snapshot_dids", [])),
                j1939_spn=j.get("spn"),
                j1939_fmi=j.get("fmi"),
            )
        for r in e.get("routines", []):
            ecu.routines[r["id"]] = RoutineDef(**r)
        for t in ecu.dtcs.values():
            for did in t.snapshot_dids:
                if did not in ecu.dids:
                    raise ValueError(f"{key}: snapshot DID {did:#06x} of DTC {t.code:#08x} not defined")
        ecus[key] = ecu
    return Description(ecus=ecus, network=raw["network"])
