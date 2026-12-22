"""OMM (JSON/CSV/XML), TLE (2-line/3-line), and CDM covariance parsers with quarantine reporting."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from typing import Any

from orbitalguard_core.constants import (
    EARTH_MU_KM3_S2,
    EARTH_RADIUS_KM,
    SECONDS_PER_DAY,
)
from orbitalguard_core.schemas import (
    CovarianceRecord,
    IngestionResult,
    ObjectType,
    OrbitalElementRecord,
    RejectionRecord,
    SourceFormat,
    ensure_utc,
)

# Alpha-5 NORAD prefix mapping (letters A-Z excluding I and O)
_ALPHA5_MAP: dict[str, int] = {
    ch: idx
    for idx, ch in enumerate("ABCDEFGHJKLMNPQRSTUVWXYZ", start=10)
}


def compute_sha256(raw: str | bytes) -> str:
    """Return lowercase hex SHA-256 digest for immutable snapshot provenance."""
    payload = raw.encode("utf-8") if isinstance(raw, str) else raw
    return hashlib.sha256(payload).hexdigest()


def tle_checksum(line: str) -> int:
    """Compute standard modulo-10 TLE checksum across columns 0..67."""
    total = 0
    for ch in line[:68]:
        if ch.isdigit():
            total += int(ch)
        elif ch == "-":
            total += 1
    return total % 10


def decode_tle_norad_id(raw_id: str) -> int:
    """Decode standard 5-digit or Alpha-5 TLE catalog numbers into an integer."""
    token = raw_id.strip().upper()
    if not token:
        raise ValueError("Empty NORAD ID field")
    if token.isdigit():
        val = int(token)
        if val <= 0:
            raise ValueError(f"NORAD ID must be positive: {raw_id!r}")
        return val
    if len(token) == 5 and token[0] in _ALPHA5_MAP and token[1:].isdigit():
        return _ALPHA5_MAP[token[0]] * 10000 + int(token[1:])
    raise ValueError(f"Invalid TLE NORAD catalog number: {raw_id!r}")


def _parse_tle_decimal(field: str) -> float:
    """Parse TLE implied-decimal exponent notation such as ' 12345-4' or '-11606-4'."""
    s = field.strip()
    if not s:
        return 0.0
    if s in ("00000-0", "00000+0", "+00000-0", "-00000-0", "0"):
        return 0.0
    sign = 1.0
    if s[0] == "-":
        sign = -1.0
        s = s[1:]
    elif s[0] == "+":
        s = s[1:]
    match = re.fullmatch(r"(\d+)([+-]\d+)", s)
    if not match:
        return float(field.strip())
    mantissa_str, exp_str = match.groups()
    mantissa = float(f"0.{mantissa_str}")
    exponent = int(exp_str)
    return sign * mantissa * (10.0**exponent)


def _parse_tle_epoch(epoch_str: str) -> datetime:
    """Parse TLE YYDDD.DDDDDDDD epoch into timezone-aware UTC datetime."""
    token = epoch_str.strip()
    if len(token) < 5:
        raise ValueError(f"Malformed TLE epoch: {epoch_str!r}")
    yy = int(token[:2])
    year = 1900 + yy if yy >= 57 else 2000 + yy
    day_of_year = float(token[2:])
    if day_of_year < 1.0 or day_of_year >= 367.0:
        raise ValueError(f"TLE day-of-year out of range: {day_of_year}")
    start_of_year = datetime(year, 1, 1, tzinfo=UTC)
    return start_of_year + timedelta(days=day_of_year - 1.0)


def _parse_iso_epoch(raw: Any) -> datetime:
    """Parse ISO-8601 UTC timestamp strings into timezone-aware UTC datetime."""
    if isinstance(raw, datetime):
        return ensure_utc(raw)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Missing or invalid epoch: {raw!r}")
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return ensure_utc(dt)


def _compute_apsides_km(
    mean_motion_rev_day: float,
    eccentricity: float,
) -> tuple[float, float, float]:
    """Derive semi-major axis, apogee altitude, and perigee altitude (km)."""
    if mean_motion_rev_day <= 0.0:
        raise ValueError(f"mean_motion must be > 0, got {mean_motion_rev_day}")
    if not (0.0 <= eccentricity < 1.0):
        raise ValueError(f"eccentricity must be in [0, 1), got {eccentricity}")
    n_rad_s = mean_motion_rev_day * (2.0 * math.pi) / SECONDS_PER_DAY
    sma_km = (EARTH_MU_KM3_S2 / (n_rad_s**2)) ** (1.0 / 3.0)
    apogee_km = sma_km * (1.0 + eccentricity) - EARTH_RADIUS_KM
    perigee_km = sma_km * (1.0 - eccentricity) - EARTH_RADIUS_KM
    return sma_km, apogee_km, perigee_km


def _infer_object_type(raw_type: Any, name: str) -> ObjectType:
    if isinstance(raw_type, ObjectType):
        return raw_type
    if isinstance(raw_type, str) and raw_type.strip():
        normalized = raw_type.strip().upper().replace(" ", "_")
        if normalized in ("PAYLOAD", "PAY"):
            return ObjectType.PAYLOAD
        if normalized in ("DEBRIS", "DEB"):
            return ObjectType.DEBRIS
        if normalized in ("ROCKET_BODY", "R/B", "RB", "ROCKETBODY"):
            return ObjectType.ROCKET_BODY
    upper_name = name.upper()
    if " DEB" in upper_name or upper_name.endswith("DEB"):
        return ObjectType.DEBRIS
    if " R/B" in upper_name or upper_name.endswith("R/B"):
        return ObjectType.ROCKET_BODY
    return ObjectType.UNKNOWN


def _normalize_angle_deg(angle: float) -> float:
    val = angle % 360.0
    if val >= 360.0 or math.isclose(val, 360.0, abs_tol=1e-12):
        return 0.0
    return val


def _validate_kepler_bounds(
    norad_id: int,
    inclination_deg: float,
    eccentricity: float,
    mean_motion: float,
) -> None:
    if norad_id <= 0:
        raise ValueError(f"norad_id must be positive, got {norad_id}")
    if not (0.0 <= inclination_deg <= 180.0):
        raise ValueError(f"inclination_deg out of [0, 180]: {inclination_deg}")
    if not (0.0 <= eccentricity < 1.0):
        raise ValueError(f"eccentricity out of [0, 1): {eccentricity}")
    if mean_motion <= 0.0:
        raise ValueError(f"mean_motion must be > 0: {mean_motion}")


def _deduplicate_records(records: list[OrbitalElementRecord]) -> list[OrbitalElementRecord]:
    """Deduplicate records by norad_id, retaining the newest epoch deterministically."""
    by_id: dict[int, OrbitalElementRecord] = {}
    for rec in records:
        existing = by_id.get(rec.norad_id)
        if existing is None or rec.epoch_utc >= existing.epoch_utc:
            by_id[rec.norad_id] = rec
    return [by_id[nid] for nid in sorted(by_id)]


def _build_record_from_omm_dict(
    raw: dict[str, Any],
    source_format: SourceFormat,
) -> OrbitalElementRecord:
    upper: dict[str, Any] = {str(k).strip().upper(): v for k, v in raw.items()}

    def _get(*keys: str, default: Any = None) -> Any:
        for key in keys:
            val = upper.get(key)
            if val is not None and str(val).strip() != "":
                return val
        return default

    raw_norad = _get("NORAD_CAT_ID", "NORAD_ID", "CATNR")
    if raw_norad is None:
        raise ValueError("Missing NORAD_CAT_ID")
    norad_id = int(str(raw_norad).strip())

    name = str(_get("OBJECT_NAME", "SATNAME", default=f"NORAD-{norad_id}")).strip()
    if not name:
        name = f"NORAD-{norad_id}"
    intl_designator = str(_get("OBJECT_ID", "INTLDES", "INTL_DESIGNATOR", default="")).strip()
    epoch_utc = _parse_iso_epoch(_get("EPOCH", "EPOCH_UTC"))
    mean_motion = float(_get("MEAN_MOTION", "MEAN_MOTION_REV_DAY"))
    eccentricity = float(_get("ECCENTRICITY"))
    inclination_deg = float(_get("INCLINATION", "INCLINATION_DEG"))
    raan_deg = _normalize_angle_deg(float(_get("RA_OF_ASC_NODE", "RA_OF_ASC_NODE_DEG")))
    argp_deg = _normalize_angle_deg(float(_get("ARG_OF_PERICENTER", "ARG_OF_PERICENTER_DEG")))
    mean_anom_deg = _normalize_angle_deg(float(_get("MEAN_ANOMALY", "MEAN_ANOMALY_DEG")))

    _validate_kepler_bounds(norad_id, inclination_deg, eccentricity, mean_motion)
    sma_km, apogee_km, perigee_km = _compute_apsides_km(mean_motion, eccentricity)

    bstar = float(_get("BSTAR", default=0.0))
    mm_dot = float(_get("MEAN_MOTION_DOT", default=0.0))
    mm_ddot = float(_get("MEAN_MOTION_DDOT", default=0.0))
    eph_type = int(float(_get("EPHEMERIS_TYPE", default=0)))
    classification = str(_get("CLASSIFICATION_TYPE", default="U")).strip() or "U"
    elset_no = int(float(_get("ELEMENT_SET_NO", default=999)))
    rev_at_epoch = int(float(_get("REV_AT_EPOCH", default=0)))
    obj_type = _infer_object_type(_get("OBJECT_TYPE"), name)
    country_raw = _get("COUNTRY_CODE", "COUNTRY")
    country_code = str(country_raw).strip() if country_raw is not None else None

    return OrbitalElementRecord(
        norad_id=norad_id,
        object_name=name,
        intl_designator=intl_designator,
        object_type=obj_type,
        country_code=country_code or None,
        epoch_utc=epoch_utc,
        mean_motion_rev_day=mean_motion,
        eccentricity=eccentricity,
        inclination_deg=inclination_deg,
        ra_of_asc_node_deg=raan_deg,
        arg_of_pericenter_deg=argp_deg,
        mean_anomaly_deg=mean_anom_deg,
        bstar=bstar,
        mean_motion_dot=mm_dot,
        mean_motion_ddot=mm_ddot,
        ephemeris_type=eph_type,
        classification_type=classification,
        element_set_no=elset_no,
        rev_at_epoch=rev_at_epoch,
        semi_major_axis_km=sma_km,
        apogee_km=apogee_km,
        perigee_km=perigee_km,
        source_format=source_format,
        raw_payload=raw,
    )


def parse_tle(
    content: str,
    source_name: str = "tle_upload",
    retrieved_at: datetime | None = None,
    deduplicate: bool = True,
) -> IngestionResult:
    """Parse 2-line and 3-line TLE text with checksum and bounds validation."""
    now = ensure_utc(retrieved_at or datetime.now(UTC))
    sha256_hash = compute_sha256(content)
    lines = [(idx + 1, ln.rstrip("\r\n")) for idx, ln in enumerate(content.splitlines())]

    records: list[OrbitalElementRecord] = []
    rejections: list[RejectionRecord] = []

    i = 0
    while i < len(lines):
        line_no, raw_line = lines[i]
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue

        name: str | None = None
        if not (raw_line.startswith("1 ") and len(raw_line) >= 69):
            # Could be a 3-line name header or a malformed line
            if raw_line.startswith("2 "):
                rejections.append(
                    RejectionRecord(
                        line_number=line_no,
                        raw_identifier=raw_line[2:7].strip() or None,
                        reason="Unexpected TLE line 2 without preceding line 1",
                        raw_snippet=raw_line,
                    )
                )
                i += 1
                continue
            # Check if next non-empty line is line 1
            if i + 1 < len(lines) and lines[i + 1][1].startswith("1 "):
                name = stripped[2:].strip() if stripped.startswith("0 ") else stripped
                i += 1
                line_no, raw_line = lines[i]
            else:
                rejections.append(
                    RejectionRecord(
                        line_number=line_no,
                        raw_identifier=None,
                        reason="Malformed TLE line (expected line 1 or 3-line object name header)",
                        raw_snippet=raw_line,
                    )
                )
                i += 1
                continue

        line1_no, line1 = line_no, raw_line
        if i + 1 >= len(lines):
            rejections.append(
                RejectionRecord(
                    line_number=line1_no,
                    raw_identifier=line1[2:7].strip() or None,
                    reason="Missing TLE line 2 at end of file",
                    raw_snippet=line1,
                )
            )
            break

        line2_no, line2 = lines[i + 1]
        if not line2.startswith("2 "):
            rejections.append(
                RejectionRecord(
                    line_number=line1_no,
                    raw_identifier=line1[2:7].strip() or None,
                    reason=f"Expected TLE line 2 on line {line2_no}",
                    raw_snippet=line1,
                )
            )
            i += 1
            continue

        i += 2  # consume pair

        try:
            if len(line1) < 69 or len(line2) < 69:
                raise ValueError("TLE line shorter than 69 characters")

            if not line1[68].isdigit() or int(line1[68]) != tle_checksum(line1):
                exp1 = tle_checksum(line1)
                raise ValueError(
                    f"TLE line 1 checksum mismatch (got {line1[68]!r}, expected {exp1})"
                )
            if not line2[68].isdigit() or int(line2[68]) != tle_checksum(line2):
                exp2 = tle_checksum(line2)
                raise ValueError(
                    f"TLE line 2 checksum mismatch (got {line2[68]!r}, expected {exp2})"
                )

            norad_1 = decode_tle_norad_id(line1[2:7])
            norad_2 = decode_tle_norad_id(line2[2:7])
            if norad_1 != norad_2:
                raise ValueError(
                    f"Mismatched NORAD IDs across line 1 ({norad_1}) and line 2 ({norad_2})"
                )

            classification = line1[7].strip() or "U"
            intl_des = line1[9:17].strip()
            epoch_utc = _parse_tle_epoch(line1[18:32])
            mm_dot = float(line1[33:43].strip() or 0.0)
            mm_ddot = _parse_tle_decimal(line1[44:52])
            bstar = _parse_tle_decimal(line1[53:61])
            eph_type = int(line1[62].strip() or 0)
            elset_no = int(line1[64:68].strip() or 0)

            inclination_deg = float(line2[8:16].strip())
            raan_deg = _normalize_angle_deg(float(line2[17:25].strip()))
            eccentricity = float(f"0.{line2[26:33].strip()}")
            argp_deg = _normalize_angle_deg(float(line2[34:42].strip()))
            mean_anom_deg = _normalize_angle_deg(float(line2[43:51].strip()))
            mean_motion = float(line2[52:63].strip())
            rev_at_epoch = int(line2[63:68].strip() or 0)

            _validate_kepler_bounds(norad_1, inclination_deg, eccentricity, mean_motion)
            sma_km, apogee_km, perigee_km = _compute_apsides_km(mean_motion, eccentricity)

            resolved_name = name or f"NORAD-{norad_1}"
            records.append(
                OrbitalElementRecord(
                    norad_id=norad_1,
                    object_name=resolved_name,
                    intl_designator=intl_des,
                    object_type=_infer_object_type(None, resolved_name),
                    epoch_utc=epoch_utc,
                    mean_motion_rev_day=mean_motion,
                    eccentricity=eccentricity,
                    inclination_deg=inclination_deg,
                    ra_of_asc_node_deg=raan_deg,
                    arg_of_pericenter_deg=argp_deg,
                    mean_anomaly_deg=mean_anom_deg,
                    bstar=bstar,
                    mean_motion_dot=mm_dot,
                    mean_motion_ddot=mm_ddot,
                    ephemeris_type=eph_type,
                    classification_type=classification,
                    element_set_no=elset_no,
                    rev_at_epoch=rev_at_epoch,
                    semi_major_axis_km=sma_km,
                    apogee_km=apogee_km,
                    perigee_km=perigee_km,
                    source_format=SourceFormat.TLE,
                    raw_payload=f"{line1}\n{line2}",
                    tle_line1=line1,
                    tle_line2=line2,
                )
            )
        except Exception as exc:
            rejections.append(
                RejectionRecord(
                    line_number=line1_no,
                    raw_identifier=line1[2:7].strip() or None,
                    reason=str(exc),
                    raw_snippet=f"{line1} | {line2}",
                )
            )

    final_records = _deduplicate_records(records) if deduplicate else records
    return IngestionResult(
        source_name=source_name,
        source_format=SourceFormat.TLE,
        sha256_hash=sha256_hash,
        retrieved_at=now,
        accepted_count=len(final_records),
        rejected_count=len(rejections),
        records=final_records,
        rejection_report=rejections,
    )


def parse_omm_json(
    content: str | bytes,
    source_name: str = "omm_json_upload",
    retrieved_at: datetime | None = None,
    deduplicate: bool = True,
) -> IngestionResult:
    """Parse CCSDS/CelesTrak OMM JSON (supports 6+ digit NORAD IDs natively)."""
    now = ensure_utc(retrieved_at or datetime.now(UTC))
    sha256_hash = compute_sha256(content)
    text = content.decode("utf-8") if isinstance(content, bytes) else content

    records: list[OrbitalElementRecord] = []
    rejections: list[RejectionRecord] = []

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        return IngestionResult(
            source_name=source_name,
            source_format=SourceFormat.OMM_JSON,
            sha256_hash=sha256_hash,
            retrieved_at=now,
            accepted_count=0,
            rejected_count=1,
            records=[],
            rejection_report=[
                RejectionRecord(
                    line_number=max(1, exc.lineno),
                    reason=f"Invalid JSON payload: {exc.msg}",
                    raw_snippet=text[:200],
                )
            ],
        )

    if isinstance(parsed, dict):
        items = parsed.get("records") or parsed.get("omm") or parsed.get("data") or [parsed]
    elif isinstance(parsed, list):
        items = parsed
    else:
        items = []
        rejections.append(
            RejectionRecord(
                line_number=1,
                reason="JSON root must be an array of OMM objects or an object",
            )
        )

    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            rejections.append(
                RejectionRecord(
                    line_number=idx,
                    reason="OMM entry is not a JSON object",
                    raw_snippet=str(item)[:160],
                )
            )
            continue
        try:
            records.append(_build_record_from_omm_dict(item, SourceFormat.OMM_JSON))
        except Exception as exc:
            raw_id = item.get("NORAD_CAT_ID") or item.get("norad_id")
            rejections.append(
                RejectionRecord(
                    line_number=idx,
                    raw_identifier=str(raw_id) if raw_id is not None else None,
                    reason=str(exc),
                    raw_snippet=json.dumps(item)[:200],
                )
            )

    final_records = _deduplicate_records(records) if deduplicate else records
    return IngestionResult(
        source_name=source_name,
        source_format=SourceFormat.OMM_JSON,
        sha256_hash=sha256_hash,
        retrieved_at=now,
        accepted_count=len(final_records),
        rejected_count=len(rejections),
        records=final_records,
        rejection_report=rejections,
    )


def parse_omm_csv(
    content: str | bytes,
    source_name: str = "omm_csv_upload",
    retrieved_at: datetime | None = None,
    deduplicate: bool = True,
) -> IngestionResult:
    """Parse CelesTrak OMM CSV format with per-row validation and rejection logging."""
    now = ensure_utc(retrieved_at or datetime.now(UTC))
    sha256_hash = compute_sha256(content)
    text = content.decode("utf-8-sig") if isinstance(content, bytes) else content.lstrip("\ufeff")

    reader = csv.DictReader(io.StringIO(text))
    records: list[OrbitalElementRecord] = []
    rejections: list[RejectionRecord] = []

    if not reader.fieldnames:
        return IngestionResult(
            source_name=source_name,
            source_format=SourceFormat.OMM_CSV,
            sha256_hash=sha256_hash,
            retrieved_at=now,
            accepted_count=0,
            rejected_count=1,
            records=[],
            rejection_report=[
                RejectionRecord(line_number=1, reason="Empty CSV or missing header row")
            ],
        )

    for line_no, row in enumerate(reader, start=2):
        # Skip completely empty rows
        if not any(v and str(v).strip() for v in row.values() if v is not None):
            continue
        try:
            records.append(_build_record_from_omm_dict(dict(row), SourceFormat.OMM_CSV))
        except Exception as exc:
            raw_id = row.get("NORAD_CAT_ID") or row.get("norad_id")
            rejections.append(
                RejectionRecord(
                    line_number=line_no,
                    raw_identifier=str(raw_id) if raw_id is not None else None,
                    reason=str(exc),
                    raw_snippet=str(dict(row))[:200],
                )
            )

    final_records = _deduplicate_records(records) if deduplicate else records
    return IngestionResult(
        source_name=source_name,
        source_format=SourceFormat.OMM_CSV,
        sha256_hash=sha256_hash,
        retrieved_at=now,
        accepted_count=len(final_records),
        rejected_count=len(rejections),
        records=final_records,
        rejection_report=rejections,
    )


def _strip_xml_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_omm_xml(
    content: str | bytes,
    source_name: str = "omm_xml_upload",
    retrieved_at: datetime | None = None,
    deduplicate: bool = True,
) -> IngestionResult:
    """Parse CCSDS OMM XML (single <omm> or <ndm> bundle) safely."""
    now = ensure_utc(retrieved_at or datetime.now(UTC))
    sha256_hash = compute_sha256(content)
    text = content.decode("utf-8") if isinstance(content, bytes) else content

    # Reject XML DOCTYPE declarations as a hardening measure against XXE
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        return IngestionResult(
            source_name=source_name,
            source_format=SourceFormat.OMM_XML,
            sha256_hash=sha256_hash,
            retrieved_at=now,
            accepted_count=0,
            rejected_count=1,
            records=[],
            rejection_report=[
                RejectionRecord(
                    line_number=1,
                    reason="XML DOCTYPE/ENTITY declarations are forbidden",
                )
            ],
        )

    records: list[OrbitalElementRecord] = []
    rejections: list[RejectionRecord] = []

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return IngestionResult(
            source_name=source_name,
            source_format=SourceFormat.OMM_XML,
            sha256_hash=sha256_hash,
            retrieved_at=now,
            accepted_count=0,
            rejected_count=1,
            records=[],
            rejection_report=[
                RejectionRecord(
                    line_number=1,
                    reason=f"Invalid XML payload: {exc}",
                    raw_snippet=text[:200],
                )
            ],
        )

    omm_nodes = (
        [root]
        if _strip_xml_ns(root.tag).lower() == "omm"
        else [el for el in root.iter() if _strip_xml_ns(el.tag).lower() == "omm"]
    )
    if not omm_nodes:
        rejections.append(
            RejectionRecord(line_number=1, reason="No <omm> elements found in XML payload")
        )

    for idx, omm_el in enumerate(omm_nodes, start=1):
        flat: dict[str, Any] = {}
        for child in omm_el.iter():
            tag = _strip_xml_ns(child.tag).upper()
            if child.text and child.text.strip():
                flat[tag] = child.text.strip()
        try:
            records.append(_build_record_from_omm_dict(flat, SourceFormat.OMM_XML))
        except Exception as exc:
            raw_id = flat.get("NORAD_CAT_ID")
            rejections.append(
                RejectionRecord(
                    line_number=idx,
                    raw_identifier=str(raw_id) if raw_id is not None else None,
                    reason=str(exc),
                    raw_snippet=str(flat)[:200],
                )
            )

    final_records = _deduplicate_records(records) if deduplicate else records
    return IngestionResult(
        source_name=source_name,
        source_format=SourceFormat.OMM_XML,
        sha256_hash=sha256_hash,
        retrieved_at=now,
        accepted_count=len(final_records),
        rejected_count=len(rejections),
        records=final_records,
        rejection_report=rejections,
    )


def parse_auto(
    content: str | bytes,
    source_name: str = "catalog_upload",
    explicit_format: SourceFormat | None = None,
    retrieved_at: datetime | None = None,
    deduplicate: bool = True,
) -> IngestionResult:
    """Auto-detect and parse OMM JSON, OMM CSV, OMM XML, or TLE."""
    fmt = explicit_format
    if fmt is None:
        lower_name = source_name.lower()
        text_preview = (
            content[:256].decode("utf-8", errors="ignore")
            if isinstance(content, bytes)
            else content[:256]
        ).lstrip()
        if lower_name.endswith(".json") or text_preview.startswith(("[", "{")):
            fmt = SourceFormat.OMM_JSON
        elif lower_name.endswith(".xml") or text_preview.startswith("<"):
            fmt = SourceFormat.OMM_XML
        elif lower_name.endswith(".csv") or (
            "NORAD_CAT_ID" in text_preview.upper() and "," in text_preview
        ):
            fmt = SourceFormat.OMM_CSV
        else:
            fmt = SourceFormat.TLE

    if fmt == SourceFormat.OMM_JSON:
        return parse_omm_json(content, source_name, retrieved_at, deduplicate=deduplicate)
    if fmt == SourceFormat.OMM_CSV:
        return parse_omm_csv(content, source_name, retrieved_at, deduplicate=deduplicate)
    if fmt == SourceFormat.OMM_XML:
        return parse_omm_xml(content, source_name, retrieved_at, deduplicate=deduplicate)
    text = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else content
    return parse_tle(text, source_name, retrieved_at, deduplicate=deduplicate)


def parse_cdm_covariances(
    content: str | bytes,
) -> tuple[list[CovarianceRecord], list[RejectionRecord]]:
    """Parse optional CDM covariance JSON blocks (3x3 or 6x6 matrices or RTN scalars)."""
    text = content.decode("utf-8") if isinstance(content, bytes) else content
    covariances: list[CovarianceRecord] = []
    rejections: list[RejectionRecord] = []

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], [
            RejectionRecord(
                line_number=max(1, exc.lineno),
                reason=f"Invalid CDM JSON: {exc.msg}",
            )
        ]

    items = (
        parsed.get("covariances") or parsed.get("records") or [parsed]
        if isinstance(parsed, dict)
        else parsed
        if isinstance(parsed, list)
        else []
    )
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            rejections.append(
                RejectionRecord(line_number=idx, reason="CDM covariance entry must be an object")
            )
            continue
        try:
            if "matrix" in item:
                covariances.append(CovarianceRecord.model_validate(item))
                continue

            # Support CCSDS CDM flat RTN position covariance fields (km^2 or m^2)
            norad_id = int(item.get("norad_id") or item.get("NORAD_CAT_ID") or 0)
            epoch = _parse_iso_epoch(item.get("epoch_utc") or item.get("EPOCH") or item.get("TCA"))
            crr = float(item["CR_R"])
            ctr = float(item["CT_R"])
            ctt = float(item["CT_T"])
            cnr = float(item["CN_R"])
            cnt = float(item["CN_T"])
            cnn = float(item["CN_N"])
            # Convert m^2 to km^2 if units explicitly specified as m2
            scale = 1e-6 if str(item.get("units", "km2")).lower() in ("m2", "m^2") else 1.0
            matrix = [
                [crr * scale, ctr * scale, cnr * scale],
                [ctr * scale, ctt * scale, cnt * scale],
                [cnr * scale, cnt * scale, cnn * scale],
            ]
            covariances.append(
                CovarianceRecord(
                    norad_id=norad_id,
                    epoch_utc=epoch,
                    reference_frame=str(item.get("reference_frame", "RTN")),
                    matrix=matrix,
                    hard_body_radius_m=float(item.get("hard_body_radius_m", 10.0)),
                    cdm_id=item.get("cdm_id") or item.get("MESSAGE_ID"),
                )
            )
        except Exception as exc:
            rejections.append(
                RejectionRecord(
                    line_number=idx,
                    raw_identifier=str(item.get("norad_id") or item.get("NORAD_CAT_ID") or ""),
                    reason=str(exc),
                )
            )
    return covariances, rejections
