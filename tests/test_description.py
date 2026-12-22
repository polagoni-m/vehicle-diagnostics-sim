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


def _write_desc(tmp_path, mutate):
    """Copy the shipped description with the BMS entry changed by ``mutate`` and return its path."""
    import yaml

    raw = yaml.safe_load(description.DEFAULT_PATH.read_text())
    mutate(raw["ecus"]["bms"])
    path = tmp_path / "desc.yaml"
    path.write_text(yaml.safe_dump(raw))
    return path


@pytest.mark.req("SYS-012")
def test_description_rejects_duplicate_did(tmp_path):
    """A DID defined twice for one ECU is a load error, not a silent override."""
    path = _write_desc(tmp_path, lambda e: e.setdefault("extra_dids", []).append(dict(e["dids"][0])))
    with pytest.raises(ValueError, match="duplicate DID"):
        description.load(path)


@pytest.mark.req("SYS-012", "SYS-006")
def test_description_rejects_undefined_snapshot_did(tmp_path):
    """A DTC whose snapshot record names an undefined DID is a load error."""
    path = _write_desc(tmp_path, lambda e: e["dtcs"][0].setdefault("snapshot_dids", []).append(0xBEEF))
    with pytest.raises(ValueError, match="snapshot DID 0xbeef"):
        description.load(path)


@pytest.mark.req("SYS-012")
def test_bytes_and_array_codecs_check_length():
    """Raw-bytes DIDs pass through unchanged; wrong byte or value counts raise; unknown names raise KeyError."""
    bms = DESC.ecus["bms"]
    date = bms.dids[0xF199]
    assert date.decode(date.encode(b"\x26\x12\x22\x01")) == b"\x26\x12\x22\x01"
    with pytest.raises(ValueError):
        date.encode(b"\x26\x12")
    with pytest.raises(ValueError):
        bms.dids[0x4003].encode([3.7] * 15)
    assert bms.did_by_name("soc").id == 0x4002
    with pytest.raises(KeyError):
        bms.did_by_name("no_such_did")
    with pytest.raises(KeyError):
        bms.dtc_by_name("no_such_dtc")
