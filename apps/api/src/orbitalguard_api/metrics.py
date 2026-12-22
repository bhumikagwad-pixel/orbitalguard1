"""Prometheus instrumentation metrics for OrbitalGuard API and workers."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

INGESTIONS_TOTAL = Counter(
    "orbitalguard_ingestions_total",
    "Total catalog ingestions processed",
    labelnames=("source_type", "status"),
)

RUNS_TOTAL = Counter(
    "orbitalguard_runs_total",
    "Total conjunction screening runs by final status",
    labelnames=("status",),
)

RUN_DURATION_SECONDS = Histogram(
    "orbitalguard_run_duration_seconds",
    "End-to-end screening run latency in seconds",
    buckets=(0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0),
)

EVENTS_SCREENED_GAUGE = Gauge(
    "orbitalguard_last_run_events",
    "Number of conjunction events detected in the most recent completed run",
)

ALERTS_DISPATCHED_TOTAL = Counter(
    "orbitalguard_alerts_dispatched_total",
    "Total alert deliveries evaluated/dispatched",
    labelnames=("status",),
)
