"""ISO 13400-2 (DoIP) message layout and constants.

Generic header (8 bytes): protocol version, inverse version, payload type (16 bit),
payload length (32 bit), big-endian.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

HEADER = struct.Struct(">BBHI")
DEFAULT_VERSION = 0x02  # ISO 13400-2:2012
ACCEPTED_VERSIONS = {0x01, 0x02, 0x03}
DEFAULT_ID_REQ_VERSION = 0xFF  # allowed only on vehicle identification requests
DOIP_PORT = 13400
MAX_PAYLOAD = 4095 + 4  # largest UDS message plus SA/TA

# payload types
GENERIC_NACK = 0x0000
VEHICLE_ID_REQ = 0x0001
VEHICLE_ID_REQ_EID = 0x0002
VEHICLE_ID_REQ_VIN = 0x0003
VEHICLE_ANNOUNCEMENT = 0x0004
ROUTING_ACTIVATION_REQ = 0x0005
ROUTING_ACTIVATION_RES = 0x0006
ALIVE_CHECK_REQ = 0x0007
ALIVE_CHECK_RES = 0x0008
ENTITY_STATUS_REQ = 0x4001
ENTITY_STATUS_RES = 0x4002
POWER_MODE_REQ = 0x4003
POWER_MODE_RES = 0x4004
DIAG_MESSAGE = 0x8001
DIAG_ACK = 0x8002
DIAG_NACK = 0x8003

ID_REQUEST_TYPES = {VEHICLE_ID_REQ, VEHICLE_ID_REQ_EID, VEHICLE_ID_REQ_VIN}

KNOWN_TYPES = {
    GENERIC_NACK, VEHICLE_ID_REQ, VEHICLE_ID_REQ_EID, VEHICLE_ID_REQ_VIN, VEHICLE_ANNOUNCEMENT,
    ROUTING_ACTIVATION_REQ, ROUTING_ACTIVATION_RES, ALIVE_CHECK_REQ, ALIVE_CHECK_RES,
    ENTITY_STATUS_REQ, ENTITY_STATUS_RES, POWER_MODE_REQ, POWER_MODE_RES,
    DIAG_MESSAGE, DIAG_ACK, DIAG_NACK,
}  # fmt: skip

# generic header NACK codes
NACK_INCORRECT_PATTERN = 0x00
NACK_UNKNOWN_PAYLOAD_TYPE = 0x01
NACK_MESSAGE_TOO_LARGE = 0x02
NACK_OUT_OF_MEMORY = 0x03
NACK_INVALID_PAYLOAD_LENGTH = 0x04

# routing activation response codes
RA_DENIED_UNKNOWN_SA = 0x00
RA_DENIED_ALL_SOCKETS_REGISTERED = 0x01
RA_DENIED_SA_DIFFERENT = 0x02
RA_DENIED_SA_ALREADY_REGISTERED = 0x03
RA_DENIED_MISSING_AUTH = 0x04
RA_DENIED_UNSUPPORTED_TYPE = 0x06
RA_SUCCESS = 0x10

# diagnostic message NACK codes
DIAG_NACK_INVALID_SA = 0x02
DIAG_NACK_UNKNOWN_TA = 0x03
DIAG_NACK_MESSAGE_TOO_LARGE = 0x04
DIAG_NACK_OUT_OF_MEMORY = 0x05
DIAG_NACK_TARGET_UNREACHABLE = 0x06

TESTER_SA_RANGE = range(0x0E00, 0x1000)


def pack(payload_type: int, payload: bytes = b"", version: int = DEFAULT_VERSION) -> bytes:
    return HEADER.pack(version, version ^ 0xFF, payload_type, len(payload)) + payload


@dataclass
class Header:
    version: int
    inverse: int
    payload_type: int
    length: int

    @classmethod
    def parse(cls, data: bytes) -> Header:
        return cls(*HEADER.unpack(data[:8]))

    @property
    def pattern_ok(self) -> bool:
        return self.version in ACCEPTED_VERSIONS and self.inverse == self.version ^ 0xFF

    @property
    def id_request_pattern_ok(self) -> bool:
        """Vehicle identification requests may also use the default version 0xFF / 0x00."""
        default = self.version == DEFAULT_ID_REQ_VERSION and self.inverse == 0x00
        return self.pattern_ok or (default and self.payload_type in ID_REQUEST_TYPES)


def mac_bytes(text: str) -> bytes:
    return bytes(int(x, 16) for x in text.split(":"))


def vehicle_announcement(vin: str, la: int, eid: bytes, gid: bytes, further_action: int = 0) -> bytes:
    return vin.encode("ascii") + la.to_bytes(2, "big") + eid + gid + bytes([further_action, 0x00])


def parse_announcement(payload: bytes) -> dict:
    return {
        "vin": payload[0:17].decode("ascii"),
        "logical_address": int.from_bytes(payload[17:19], "big"),
        "eid": payload[19:25].hex(":"),
        "gid": payload[25:31].hex(":"),
        "further_action": payload[31],
        "sync_status": payload[32] if len(payload) > 32 else None,
    }


# payload length rules used for NACK 0x04 (exact length, or a minimum when negative)
def length_ok(payload_type: int, length: int) -> bool:
    rules = {
        VEHICLE_ID_REQ: 0,
        VEHICLE_ID_REQ_EID: 6,
        VEHICLE_ID_REQ_VIN: 17,
        ALIVE_CHECK_RES: 2,
        ENTITY_STATUS_REQ: 0,
        POWER_MODE_REQ: 0,
    }
    if payload_type == ROUTING_ACTIVATION_REQ:
        return length in (7, 11)
    if payload_type == DIAG_MESSAGE:
        return length >= 5
    if payload_type in rules:
        return length == rules[payload_type]
    return True
