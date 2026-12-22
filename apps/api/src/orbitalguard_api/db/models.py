"""Canonical SQLAlchemy 2.0 models matching the OrbitalGuard schema specification."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from orbitalguard_api.db.base import Base, BigIntArrayVariant, JSONBVariant


def _utcnow() -> datetime:
    return datetime.now(UTC)


class DataSource(Base):
    __tablename__ = "data_sources"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    format: Mapped[str] = mapped_column(String(32), nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejection_report: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONBVariant, nullable=False, default=list
    )
    covariances_json: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONBVariant, nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="READY")
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )

    element_sets: Mapped[list[OrbitalElementSet]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )
    runs: Mapped[list[AnalysisRun]] = relationship(back_populates="source")


class OrbitalObject(Base):
    __tablename__ = "orbital_objects"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    norad_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    intl_designator: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    object_type: Mapped[str] = mapped_column(String(32), nullable=False, default="UNKNOWN")
    country_code: Mapped[str | None] = mapped_column(String(32), nullable=True)

    element_sets: Mapped[list[OrbitalElementSet]] = relationship(
        back_populates="orbital_object", cascade="all, delete-orphan"
    )


class OrbitalElementSet(Base):
    __tablename__ = "orbital_element_sets"
    __table_args__ = (Index("ix_element_sets_source_object", "source_id", "object_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    object_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orbital_objects.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False
    )
    epoch_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    inclination_deg: Mapped[float] = mapped_column(Float, nullable=False)
    eccentricity: Mapped[float] = mapped_column(Float, nullable=False)
    mean_motion: Mapped[float] = mapped_column(Float, nullable=False)
    bstar: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    apogee_km: Mapped[float] = mapped_column(Float, nullable=False)
    perigee_km: Mapped[float] = mapped_column(Float, nullable=False)
    normalized_record: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False)
    raw_payload: Mapped[dict[str, Any] | str] = mapped_column(JSONBVariant, nullable=False)

    orbital_object: Mapped[OrbitalObject] = relationship(back_populates="element_sets")
    source: Mapped[DataSource] = relationship(back_populates="element_sets")


class Watchlist(Base):
    __tablename__ = "watchlists"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    norad_ids: Mapped[list[int]] = mapped_column(BigIntArrayVariant, nullable=False, default=list)
    weight_profile: Mapped[dict[str, float]] = mapped_column(JSONBVariant, nullable=False)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("data_sources.id", ondelete="RESTRICT"), nullable=False
    )
    watchlist_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("watchlists.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED")
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED")
    start_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    step_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    threshold_km: Mapped[float] = mapped_column(Float, nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
    runtime_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    software_version: Mapped[str] = mapped_column(String(32), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    source: Mapped[DataSource] = relationship(back_populates="runs")
    watchlist: Mapped[Watchlist | None] = relationship()
    events: Mapped[list[ConjunctionEvent]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    benchmarks: Mapped[list[BenchmarkResult]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class ConjunctionEvent(Base):
    __tablename__ = "conjunction_events"
    __table_args__ = (Index("ix_conjunction_events_run_tca", "run_id", "tca_utc"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False
    )
    object_a_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orbital_objects.id"), nullable=False
    )
    object_b_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orbital_objects.id"), nullable=False
    )
    element_a_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orbital_element_sets.id"), nullable=False
    )
    element_b_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orbital_element_sets.id"), nullable=False
    )
    event_key: Mapped[str] = mapped_column(String(128), nullable=False)
    tca_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    miss_distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    relative_velocity_km_s: Mapped[float] = mapped_column(Float, nullable=False)
    ric_miss_json: Mapped[dict[str, float]] = mapped_column(JSONBVariant, nullable=False)
    state_json: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="events")
    object_a: Mapped[OrbitalObject] = relationship(foreign_keys=[object_a_id])
    object_b: Mapped[OrbitalObject] = relationship(foreign_keys=[object_b_id])
    element_a: Mapped[OrbitalElementSet] = relationship(foreign_keys=[element_a_id])
    element_b: Mapped[OrbitalElementSet] = relationship(foreign_keys=[element_b_id])
    assessment: Mapped[EventAssessment | None] = relationship(
        back_populates="event", uselist=False, cascade="all, delete-orphan"
    )


class EventAssessment(Base):
    __tablename__ = "event_assessments"
    __table_args__ = (
        Index("ix_event_assessments_priority_score", "priority_score"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conjunction_events.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    uncertainty_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    formal_pc: Mapped[float | None] = mapped_column(Float, nullable=True)
    proxy_uncertainty_index: Mapped[float] = mapped_column(Float, nullable=False)
    element_age_hours_a: Mapped[float] = mapped_column(Float, nullable=False)
    element_age_hours_b: Mapped[float] = mapped_column(Float, nullable=False)
    max_element_age_hours: Mapped[float] = mapped_column(Float, nullable=False)
    propagation_horizon_hours: Mapped[float] = mapped_column(Float, nullable=False)
    quality_flags: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False)
    caveat: Mapped[str] = mapped_column(Text, nullable=False)
    priority_score: Mapped[float] = mapped_column(Float, nullable=False)
    priority_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    factor_breakdown: Mapped[list[dict[str, Any]]] = mapped_column(JSONBVariant, nullable=False)
    explanation_text: Mapped[str] = mapped_column(Text, nullable=False)

    event: Mapped[ConjunctionEvent] = relationship(back_populates="assessment")


class BenchmarkResult(Base):
    __tablename__ = "benchmark_results"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False
    )
    baseline_name: Mapped[str] = mapped_column(String(64), nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False)
    rank_map_json: Mapped[dict[str, int]] = mapped_column(JSONBVariant, nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="benchmarks")


class AlertRule(Base):
    __tablename__ = "alert_rules"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    watchlist_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("watchlists.id", ondelete="SET NULL"), nullable=True
    )
    min_priority_score: Mapped[float] = mapped_column(Float, nullable=False, default=75.0)
    max_miss_distance_km: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    trigger_on_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    webhook_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    watchlist: Mapped[Watchlist | None] = relationship()
    deliveries: Mapped[list[AlertDelivery]] = relationship(
        back_populates="rule", cascade="all, delete-orphan"
    )


class AlertDelivery(Base):
    __tablename__ = "alert_deliveries"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rule_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("alert_rules.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("conjunction_events.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False)

    rule: Mapped[AlertRule] = relationship(back_populates="deliveries")
    event: Mapped[ConjunctionEvent] = relationship()
