"""Central gateway ECU model (its fault memory is driven by the DoIP router)."""

from __future__ import annotations

from ..description import EcuDef
from .base import Ecu


class Gateway(Ecu):
    def __init__(self, defn: EcuDef, vin: str, clock=None) -> None:
        super().__init__(defn, vin, clock)
        self.v["routed_request_count"] = 0

    def count_routed(self) -> None:
        with self.lock:
            self.v["routed_request_count"] = int(self.v["routed_request_count"]) + 1

    def tick(self, dt: float) -> None:
        pass
