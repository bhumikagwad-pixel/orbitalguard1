"""Initial OrbitalGuard PostgreSQL/SQLite schema.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
BIGINT_ARR_TYPE = sa.JSON().with_variant(postgresql.ARRAY(sa.BigInteger()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "data_sources",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("format", sa.String(length=32), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_count", sa.Integer(), nullable=False),
        sa.Column("rejected_count", sa.Integer(), nullable=False),
        sa.Column("rejection_report", JSON_TYPE, nullable=False),
        sa.Column("covariances_json", JSON_TYPE, nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
    )
    op.create_index("ix_data_sources_sha256_hash", "data_sources", ["sha256_hash"])

    op.create_table(
        "orbital_objects",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("norad_id", sa.BigInteger(), nullable=False, unique=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("intl_designator", sa.String(length=64), nullable=False),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("country_code", sa.String(length=32), nullable=True),
    )
    op.create_index("ix_orbital_objects_norad_id", "orbital_objects", ["norad_id"], unique=True)

    op.create_table(
        "orbital_element_sets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "object_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orbital_objects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("epoch_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("inclination_deg", sa.Float(), nullable=False),
        sa.Column("eccentricity", sa.Float(), nullable=False),
        sa.Column("mean_motion", sa.Float(), nullable=False),
        sa.Column("bstar", sa.Float(), nullable=False),
        sa.Column("apogee_km", sa.Float(), nullable=False),
        sa.Column("perigee_km", sa.Float(), nullable=False),
        sa.Column("normalized_record", JSON_TYPE, nullable=False),
        sa.Column("raw_payload", JSON_TYPE, nullable=False),
    )
    op.create_index(
        "ix_element_sets_source_object", "orbital_element_sets", ["source_id", "object_id"]
    )

    op.create_table(
        "watchlists",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("norad_ids", BIGINT_ARR_TYPE, nullable=False),
        sa.Column("weight_profile", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "source_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("data_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "watchlist_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("watchlists.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("start_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("step_seconds", sa.Integer(), nullable=False),
        sa.Column("threshold_km", sa.Float(), nullable=False),
        sa.Column("config_json", JSON_TYPE, nullable=False),
        sa.Column("runtime_ms", sa.Float(), nullable=True),
        sa.Column("software_version", sa.String(length=32), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "conjunction_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("analysis_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "object_a_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orbital_objects.id"),
            nullable=False,
        ),
        sa.Column(
            "object_b_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orbital_objects.id"),
            nullable=False,
        ),
        sa.Column(
            "element_a_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orbital_element_sets.id"),
            nullable=False,
        ),
        sa.Column(
            "element_b_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orbital_element_sets.id"),
            nullable=False,
        ),
        sa.Column("event_key", sa.String(length=128), nullable=False),
        sa.Column("tca_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("miss_distance_km", sa.Float(), nullable=False),
        sa.Column("relative_velocity_km_s", sa.Float(), nullable=False),
        sa.Column("ric_miss_json", JSON_TYPE, nullable=False),
        sa.Column("state_json", JSON_TYPE, nullable=False),
    )
    op.create_index("ix_conjunction_events_run_tca", "conjunction_events", ["run_id", "tca_utc"])

    op.create_table(
        "event_assessments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "event_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("conjunction_events.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("uncertainty_mode", sa.String(length=32), nullable=False),
        sa.Column("formal_pc", sa.Float(), nullable=True),
        sa.Column("proxy_uncertainty_index", sa.Float(), nullable=False),
        sa.Column("element_age_hours_a", sa.Float(), nullable=False),
        sa.Column("element_age_hours_b", sa.Float(), nullable=False),
        sa.Column("max_element_age_hours", sa.Float(), nullable=False),
        sa.Column("propagation_horizon_hours", sa.Float(), nullable=False),
        sa.Column("quality_flags", JSON_TYPE, nullable=False),
        sa.Column("caveat", sa.Text(), nullable=False),
        sa.Column("priority_score", sa.Float(), nullable=False),
        sa.Column("priority_rank", sa.Integer(), nullable=False),
        sa.Column("factor_breakdown", JSON_TYPE, nullable=False),
        sa.Column("explanation_text", sa.Text(), nullable=False),
    )
    op.create_index("ix_event_assessments_priority_score", "event_assessments", ["priority_score"])

    op.create_table(
        "benchmark_results",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("analysis_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("baseline_name", sa.String(length=64), nullable=False),
        sa.Column("metrics_json", JSON_TYPE, nullable=False),
        sa.Column("rank_map_json", JSON_TYPE, nullable=False),
    )

    op.create_table(
        "alert_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column(
            "watchlist_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("watchlists.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("min_priority_score", sa.Float(), nullable=False),
        sa.Column("max_miss_distance_km", sa.Float(), nullable=False),
        sa.Column("trigger_on_stale", sa.Boolean(), nullable=False),
        sa.Column("webhook_url", sa.String(length=512), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "alert_deliveries",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "rule_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("alert_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "event_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("conjunction_events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("triggered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload_json", JSON_TYPE, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("alert_deliveries")
    op.drop_table("alert_rules")
    op.drop_table("benchmark_results")
    op.drop_index("ix_event_assessments_priority_score", table_name="event_assessments")
    op.drop_table("event_assessments")
    op.drop_index("ix_conjunction_events_run_tca", table_name="conjunction_events")
    op.drop_table("conjunction_events")
    op.drop_table("analysis_runs")
    op.drop_table("watchlists")
    op.drop_index("ix_element_sets_source_object", table_name="orbital_element_sets")
    op.drop_table("orbital_element_sets")
    op.drop_index("ix_orbital_objects_norad_id", table_name="orbital_objects")
    op.drop_table("orbital_objects")
    op.drop_index("ix_data_sources_sha256_hash", table_name="data_sources")
    op.drop_table("data_sources")
