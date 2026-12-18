"""ISO 14229-1 service identifiers, negative response codes and the demo security algorithm."""

from enum import IntEnum


class SID(IntEnum):
    DIAGNOSTIC_SESSION_CONTROL = 0x10
    ECU_RESET = 0x11
    CLEAR_DIAGNOSTIC_INFORMATION = 0x14
    READ_DTC_INFORMATION = 0x19
    READ_DATA_BY_IDENTIFIER = 0x22
    SECURITY_ACCESS = 0x27
    WRITE_DATA_BY_IDENTIFIER = 0x2E
    ROUTINE_CONTROL = 0x31
    TESTER_PRESENT = 0x3E
    CONTROL_DTC_SETTING = 0x85


class NRC(IntEnum):
    GENERAL_REJECT = 0x10
    SERVICE_NOT_SUPPORTED = 0x11
    SUBFUNCTION_NOT_SUPPORTED = 0x12
    INCORRECT_MESSAGE_LENGTH = 0x13
    RESPONSE_TOO_LONG = 0x14
    CONDITIONS_NOT_CORRECT = 0x22
    REQUEST_SEQUENCE_ERROR = 0x24
    REQUEST_OUT_OF_RANGE = 0x31
    SECURITY_ACCESS_DENIED = 0x33
    INVALID_KEY = 0x35
    EXCEEDED_NUMBER_OF_ATTEMPTS = 0x36
    REQUIRED_TIME_DELAY_NOT_EXPIRED = 0x37
    RESPONSE_PENDING = 0x78
    SUBFUNCTION_NOT_SUPPORTED_IN_ACTIVE_SESSION = 0x7E
    SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION = 0x7F


# NRCs a server must not send for functionally addressed requests (ISO 14229-1, 7.5)
FUNCTIONAL_SUPPRESSED_NRCS = {0x11, 0x12, 0x31, 0x7E, 0x7F}

DEFAULT_SESSION, PROGRAMMING_SESSION, EXTENDED_SESSION = 0x01, 0x02, 0x03

# Demo seed/key algorithm. It is PUBLIC and provides no security; it only exists so
# the SecurityAccess state machine (seed, key, attempt counter, delay) can be tested.
DEMO_KEY_MASK = 0x5A5AA5A5
DEMO_KEY_ADD = 0x1F2E3D4C


def demo_key(seed: bytes, level: int) -> bytes:
    s = int.from_bytes(seed, "big") ^ DEMO_KEY_MASK
    k = ((s << 7) | (s >> 25)) & 0xFFFFFFFF
    k = (k + DEMO_KEY_ADD * level) & 0xFFFFFFFF
    return k.to_bytes(4, "big")
