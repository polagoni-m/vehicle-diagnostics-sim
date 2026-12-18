"""The YAML diagnostic description loads and its DID codecs round-trip."""

import pytest

from vds import description

DESC = description.load()


@pytest.mark.req("SYS-012")
def test_description_tables_loaded():
    """Three ECUs with DIDs, DTCs and routines; snapshot DIDs all defined."""
    assert set(DESC.ecus) == {"gateway", "bms", "inverter"}
    bms = DESC.ecus["bms"]
    assert bms.logical_address == 0x1001 and bms.request_id == 0x7E1
    assert 0xF190 in bms.dids and 0x4003 in bms.dids
    assert len(bms.dtcs) == 6 and len(DESC.ecus["inverter"].dtcs) == 3
    assert DESC.ecus["inverter"].dtc_by_name("motor_overtemperature").j1939_spn == 520200


@pytest.mark.req("SYS-012")
@pytest.mark.parametrize(
    "ecu,did,value",
    [
        ("bms", 0x4001, 384.2),
        ("bms", 0x4002, 80.5),
        ("bms", 0x4004, [25.0] * 15 + [61.3]),
        ("bms", 0xF190, "VDSIM00000000E001"),
        ("inverter", 0x5001, -12.5),
        ("inverter", 0x5002, [-150.0, 75.0, 75.0]),
    ],
)
def test_did_codec_roundtrip(ecu, did, value):
    """encode() then decode() returns the physical value."""
    d = DESC.ecus[ecu].dids[did]
    data = d.encode(value)
    assert len(data) == d.size
    assert d.decode(data) == value


@pytest.mark.req("SYS-012")
def test_did_codec_clamps_and_checks_length():
    """Out-of-range values clamp to the raw type; wrong lengths raise."""
    soc = DESC.ecus["bms"].dids[0x4002]
    assert soc.encode(500) == b"\xff"
    with pytest.raises(ValueError):
        soc.decode(b"\x00\x00")
