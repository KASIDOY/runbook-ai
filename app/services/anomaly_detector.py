"""Deterministic machine anomaly detection engine (SDD §2.4 & §9 Step 1).

All numeric threshold comparisons execute deterministically in Python/SQL—never via LLM math.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.models.schemas import AnomalyFinding, AnomalySeverity, AnomalyThreshold, TelemetryReading

DEFAULT_THRESHOLDS: dict[str, AnomalyThreshold] = {
    "vibration_mm_s": AnomalyThreshold(metric="vibration_mm_s", warning_limit=4.5, critical_limit=7.1),
    "bearing_temp_c": AnomalyThreshold(metric="bearing_temp_c", warning_limit=80.0, critical_limit=95.0),
    "pressure_bar": AnomalyThreshold(metric="pressure_bar", warning_limit=18.0, critical_limit=22.0),
    "rpm": AnomalyThreshold(metric="rpm", warning_limit=3400.0, critical_limit=3600.0),
}


def classify_metric_severity(
    observed_value: float,
    warning_limit: float,
    critical_limit: float,
) -> AnomalySeverity:
    """Classify a single metric reading deterministically and monotonically."""
    if critical_limit < warning_limit:
        raise ValueError("critical_limit must be >= warning_limit")
    if observed_value >= critical_limit:
        return AnomalySeverity.CRITICAL
    if observed_value >= warning_limit:
        return AnomalySeverity.WARNING
    return AnomalySeverity.NORMAL


def evaluate_reading(
    reading: TelemetryReading,
    thresholds: dict[str, AnomalyThreshold] | None = None,
) -> list[AnomalyFinding]:
    """Evaluate all monitored metrics on a single TelemetryReading."""
    active_thresholds = thresholds or DEFAULT_THRESHOLDS
    findings: list[AnomalyFinding] = []
    for metric_name, threshold in active_thresholds.items():
        observed = float(getattr(reading, metric_name))
        severity = classify_metric_severity(
            observed_value=observed,
            warning_limit=threshold.warning_limit,
            critical_limit=threshold.critical_limit,
        )
        if severity != AnomalySeverity.NORMAL:
            findings.append(
                AnomalyFinding(
                    machine_id=reading.machine_id,
                    metric=metric_name,
                    observed_value=observed,
                    warning_limit=threshold.warning_limit,
                    critical_limit=threshold.critical_limit,
                    severity=severity,
                    source_citation=f"{reading.source_workbook}#telemetry!row:{reading.source_row}",
                )
            )
    return findings


def evaluate_batch(
    readings: Iterable[TelemetryReading],
    thresholds: dict[str, AnomalyThreshold] | None = None,
) -> list[AnomalyFinding]:
    """Evaluate a batch of telemetry readings and return all WARNING/CRITICAL findings."""
    results: list[AnomalyFinding] = []
    for reading in readings:
        results.extend(evaluate_reading(reading, thresholds=thresholds))
    return results
