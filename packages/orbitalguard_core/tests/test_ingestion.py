"""Unit tests for OMM/TLE/CDM ingestion, 6-digit NORAD support, validation, and adapters."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from orbitalguard_core.ingestion import (
    CelestrakOMMAdapter,
    LocalFileAdapter,
    SpaceTrackAdapter,
    compute_sha256,
    decode_tle_norad_id,
    parse_auto,
    parse_cdm_covariances,
    parse_omm_csv,
    parse_omm_json,
    parse_omm_xml,
    parse_tle,
    tle_checksum,
)
from orbitalguard_core.schemas import ObjectType, SourceFormat


def _with_tle_checksum(line_without_chk: str) -> str:
    padded = line_without_chk[:68].ljust(68)
    return f"{padded}{tle_checksum(padded)}"


ISS_L1 = _with_tle_checksum(
    "1 25544U 98067A   26340.50000000  .00016717  00000-0  10270-3 0  9000"
)
ISS_L2 = _with_tle_checksum(
    "2 25544  51.6416 247.4627 0006703 130.5360 325.0288 15.49815351480000"
)
ALPHA5_L1 = _with_tle_checksum(
    "1 A0042U 26001A   26340.50000000  .00002100  00000-0  12000-4 0  9990"
)
ALPHA5_L2 = _with_tle_checksum(
    "2 A0042  97.4500 120.1000 0012000  45.0000 315.0000 15.10000000 10000"
)


def test_parse_tle_3line_and_alpha5_6digit() -> None:
    content = f"""
ISS (ZARYA)
{ISS_L1}
{ISS_L2}
0 FUTURE-SAT-6DIGIT
{ALPHA5_L1}
{ALPHA5_L2}
"""
    res = parse_tle(content, source_name="sample.tle")
    assert res.accepted_count == 2
    assert res.rejected_count == 0
    assert res.sha256_hash == compute_sha256(content)
    assert res.records[0].norad_id == 25544
    assert res.records[0].object_name == "ISS (ZARYA)"
    assert 400.0 < res.records[0].perigee_km <= res.records[0].apogee_km < 500.0
    assert res.records[1].norad_id == 100042
    assert res.records[1].object_name == "FUTURE-SAT-6DIGIT"
    assert decode_tle_norad_id("A0042") == 100042


def test_parse_tle_quarantines_malformed_lines() -> None:
    bad_chk_l1 = ISS_L1[:-1] + str((int(ISS_L1[-1]) + 1) % 10)
    mismatch_l2 = _with_tle_checksum(
        "2 99999  51.6416 247.4627 0006703 130.5360 325.0288 15.49815351480000"
    )
    content = "\n".join(
        [
            bad_chk_l1,
            ISS_L2,
            ISS_L1,
            mismatch_l2,
            ALPHA5_L1,
            ALPHA5_L2,
            "GARBAGE LINE WITHOUT PAIR",
        ]
    )
    res = parse_tle(content)
    assert res.accepted_count == 1
    assert res.records[0].norad_id == 100042
    assert res.rejected_count == 3
    reasons = " | ".join(r.reason for r in res.rejection_report)
    assert "checksum mismatch" in reasons
    assert "Mismatched NORAD IDs" in reasons


def test_parse_omm_json_6digit_and_validation() -> None:
    payload = [
        {
            "OBJECT_NAME": "STARLINK-105432",
            "OBJECT_ID": "2026-044A",
            "EPOCH": "2026-12-07T12:00:00Z",
            "MEAN_MOTION": 15.064,
            "ECCENTRICITY": 0.00014,
            "INCLINATION": 53.16,
            "RA_OF_ASC_NODE": 180.5,
            "ARG_OF_PERICENTER": 90.0,
            "MEAN_ANOMALY": 270.0,
            "EPHEMERIS_TYPE": 0,
            "CLASSIFICATION_TYPE": "U",
            "NORAD_CAT_ID": 105432,
            "ELEMENT_SET_NO": 999,
            "REV_AT_EPOCH": 1200,
            "BSTAR": 0.00015,
            "MEAN_MOTION_DOT": 0.00002,
            "MEAN_MOTION_DDOT": 0.0,
            "OBJECT_TYPE": "PAYLOAD",
        },
        {
            "OBJECT_NAME": "INVALID-ECCENTRICITY",
            "EPOCH": "2026-12-07T12:00:00Z",
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 1.05,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 10.0,
            "ARG_OF_PERICENTER": 20.0,
            "MEAN_ANOMALY": 30.0,
            "NORAD_CAT_ID": 105433,
        },
    ]
    res = parse_omm_json(json.dumps(payload), source_name="starlink.json")
    assert res.accepted_count == 1
    assert res.rejected_count == 1
    assert res.records[0].norad_id == 105432
    assert res.records[0].object_type == ObjectType.PAYLOAD
    assert res.rejection_report[0].raw_identifier == "105433"
    assert "eccentricity" in res.rejection_report[0].reason


def test_parse_omm_csv_and_xml_6digit() -> None:
    csv_text = (
        "OBJECT_NAME,OBJECT_ID,EPOCH,MEAN_MOTION,ECCENTRICITY,INCLINATION,"
        "RA_OF_ASC_NODE,ARG_OF_PERICENTER,MEAN_ANOMALY,NORAD_CAT_ID,BSTAR,OBJECT_TYPE\n"
        "COSMOS 2251 DEB,1993-036SX,2026-12-06T00:00:00Z,14.32,0.004,74.03,"
        "40.1,12.0,88.0,210045,0.0004,DEBRIS\n"
        "BAD_INC,2026-001B,2026-12-06T00:00:00Z,14.32,0.004,195.0,"
        "40.1,12.0,88.0,210046,0.0,DEBRIS\n"
    )
    csv_res = parse_omm_csv(csv_text, source_name="debris.csv")
    assert csv_res.accepted_count == 1
    assert csv_res.rejected_count == 1
    assert csv_res.records[0].norad_id == 210045
    assert csv_res.records[0].object_type == ObjectType.DEBRIS
    assert csv_res.rejection_report[0].line_number == 3

    xml_text = """<?xml version="1.0" encoding="UTF-8"?>
<ndm>
  <omm>
    <body>
      <segment>
        <metadata>
          <OBJECT_NAME>CONSTELLATION-300001</OBJECT_NAME>
          <OBJECT_ID>2026-099A</OBJECT_ID>
        </metadata>
        <data>
          <meanElements>
            <EPOCH>2026-12-07T06:00:00Z</EPOCH>
            <MEAN_MOTION>15.20</MEAN_MOTION>
            <ECCENTRICITY>0.0005</ECCENTRICITY>
            <INCLINATION>97.4</INCLINATION>
            <RA_OF_ASC_NODE>110.0</RA_OF_ASC_NODE>
            <ARG_OF_PERICENTER>20.0</ARG_OF_PERICENTER>
            <MEAN_ANOMALY>5.0</MEAN_ANOMALY>
          </meanElements>
          <tleParameters>
            <NORAD_CAT_ID>300001</NORAD_CAT_ID>
            <BSTAR>0.00005</BSTAR>
          </tleParameters>
        </data>
      </segment>
    </body>
  </omm>
</ndm>"""
    xml_res = parse_omm_xml(xml_text, source_name="omm.xml")
    assert xml_res.accepted_count == 1
    assert xml_res.rejected_count == 0
    assert xml_res.records[0].norad_id == 300001


def test_deduplication_retains_latest_epoch() -> None:
    payload = [
        {
            "OBJECT_NAME": "SAT-OLD",
            "EPOCH": "2026-12-01T00:00:00Z",
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 0.001,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 10.0,
            "ARG_OF_PERICENTER": 20.0,
            "MEAN_ANOMALY": 30.0,
            "NORAD_CAT_ID": 555555,
        },
        {
            "OBJECT_NAME": "SAT-NEW",
            "EPOCH": "2026-12-07T00:00:00Z",
            "MEAN_MOTION": 15.01,
            "ECCENTRICITY": 0.001,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 10.0,
            "ARG_OF_PERICENTER": 20.0,
            "MEAN_ANOMALY": 30.0,
            "NORAD_CAT_ID": 555555,
        },
    ]
    res = parse_auto(json.dumps(payload), source_name="dedup.json")
    assert res.accepted_count == 1
    assert res.records[0].object_name == "SAT-NEW"
    assert res.records[0].epoch_utc == datetime(2026, 12, 7, 0, 0, tzinfo=UTC)


def test_celestrak_adapter_etag_and_retry() -> None:
    calls = 0
    sample_json = json.dumps(
        [
            {
                "OBJECT_NAME": "TEST-SAT",
                "EPOCH": "2026-12-07T00:00:00Z",
                "MEAN_MOTION": 15.1,
                "ECCENTRICITY": 0.0005,
                "INCLINATION": 51.6,
                "RA_OF_ASC_NODE": 45.0,
                "ARG_OF_PERICENTER": 10.0,
                "MEAN_ANOMALY": 20.0,
                "NORAD_CAT_ID": 123456,
            }
        ]
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, text="rate limited")
        if calls == 2:
            return httpx.Response(200, content=sample_json, headers={"ETag": '"v1"'})
        assert request.headers.get("If-None-Match") == '"v1"'
        return httpx.Response(304)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    cache: dict[str, tuple[str, bytes]] = {}
    adapter = CelestrakOMMAdapter(
        group="active",
        output_format=SourceFormat.OMM_JSON,
        backoff_base_seconds=0.0,
        etag_cache=cache,
        client=client,
    )
    first = adapter.fetch()
    second = adapter.fetch()
    assert calls == 3
    assert first.accepted_count == 1
    assert second.accepted_count == 1
    assert second.records[0].norad_id == 123456


def test_spacetrack_adapter_requires_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SPACETRACK_USERNAME", raising=False)
    monkeypatch.delenv("SPACETRACK_PASSWORD", raising=False)
    adapter = SpaceTrackAdapter()
    assert not adapter.is_configured()
    with pytest.raises(RuntimeError, match="disabled"):
        adapter.fetch()


def test_local_file_adapter_and_cdm_covariance_parser() -> None:
    adapter = LocalFileAdapter(content=f"ISS\n{ISS_L1}\n{ISS_L2}", source_name="iss.tle")
    res = adapter.fetch()
    assert res.accepted_count == 1

    cdm_payload = json.dumps(
        [
            {
                "norad_id": 25544,
                "epoch_utc": "2026-12-07T12:00:00Z",
                "reference_frame": "RTN",
                "CR_R": 0.04,
                "CT_R": 0.001,
                "CT_T": 0.25,
                "CN_R": 0.0,
                "CN_T": 0.0,
                "CN_N": 0.02,
            },
            {"norad_id": 100042, "matrix": [[1.0, 0.0], [0.0, 1.0]]},
        ]
    )
    covs, rej = parse_cdm_covariances(cdm_payload)
    assert len(covs) == 1
    assert len(rej) == 1
    assert covs[0].norad_id == 25544
