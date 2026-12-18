"""Wide Plant KPI Time-Series Excel parser with Data Cleansing & Shutdown Tagging.

Supports real industrial performance workbooks with columns:
  Report | Object | Group | Variable | Units | <date_1> | <date_2> | ...

Data Cleansing Rules:
  1. Per (machine_id, date), if Speed <= 0 (or Mass Flow <= 1 when Speed row is absent),
     tag that timestamp as `SHUTDOWN`.
  2. Exclude `SHUTDOWN` timestamps (and physically impossible efficiency glitches <=0% or >100%)
     from baseline mean/std and anomaly detection so shutdown periods never cause false alarms.
  3. Preserve full cleansing telemetry (`running_points`, `shutdown_points`, `cleansed_outliers`,
     `latest_state`) for transparent engineering review in the dashboard and API.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.models.schemas import AnomalySeverity, KpiAnomalyFinding, RunbookStep

WIDE_KPI_PREFIX_COLS = ("report", "object", "group", "variable", "units")

COMPRESSOR_RUNBOOKS: list[RunbookStep] = [
    RunbookStep(
        runbook_id="RB-COMP-EFF-01",
        machine_type="Centrifugal Compressor",
        failure_mode="Polytropic Efficiency drop fouling intercooler",
        step_order=1,
        instruction="Compare ST#1 and ST#2 Polytropic Efficiency against clean baseline; check intercooler delta-T and fouling.",
        source_citation="builtin-compressor-sop#RB-COMP-EFF-01!step:1",
    ),
    RunbookStep(
        runbook_id="RB-COMP-EFF-01",
        machine_type="Centrifugal Compressor",
        failure_mode="Polytropic Efficiency drop fouling intercooler",
        step_order=2,
        instruction="Verify gas Molecular Weight (MW) composition shift and inspect anti-surge recycle valve leakage.",
        source_citation="builtin-compressor-sop#RB-COMP-EFF-01!step:2",
    ),
    RunbookStep(
        runbook_id="RB-COMP-TEMP-02",
        machine_type="Centrifugal Compressor",
        failure_mode="Outlet Temperature high overheating discharge",
        step_order=1,
        instruction="Inspect suction inlet temperature, cooling water flow to intercooler, and discharge temperature transmitter.",
        source_citation="builtin-compressor-sop#RB-COMP-TEMP-02!step:1",
    ),
    RunbookStep(
        runbook_id="RB-COMP-PRESS-03",
        machine_type="Centrifugal Compressor",
        failure_mode="Inlet Outlet Pressure Compression Ratio surge deviation",
        step_order=1,
        instruction="Check suction strainer differential pressure, upstream knockout drum pressure, and anti-surge margin.",
        source_citation="builtin-compressor-sop#RB-COMP-PRESS-03!step:1",
    ),
    RunbookStep(
        runbook_id="RB-COMP-TRIP-04",
        machine_type="Centrifugal Compressor",
        failure_mode="Speed zero shutdown trip mass flow drop power",
        step_order=1,
        instruction="Verify planned shutdown vs unplanned trip in DCS alarm log; inspect trip interlocks before restart.",
        source_citation="builtin-compressor-sop#RB-COMP-TRIP-04!step:1",
    ),
]


def _format_date_label(cell: Any) -> str:
    if isinstance(cell, datetime):
        return cell.strftime("%Y-%m-%d")
    return str(cell).strip()


def _to_float_or_none(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    try:
        f = float(s)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except ValueError:
        return None


def is_wide_kpi_header(headers: list[str]) -> bool:
    return len(headers) >= 6 and tuple(headers[:5]) == WIDE_KPI_PREFIX_COLS


def _is_physical_glitch(var_lower: str, value: float) -> bool:
    """Detect physically impossible sensor/calculation glitches during RUNNING periods."""
    if "efficiency" in var_lower and (value <= 0.0 or value > 100.0):
        return True
    if "speed" in var_lower and value < 0.0:
        return True
    if "mass flow" in var_lower and value < 0.0:
        return True
    return False


def parse_wide_kpi_sheet(
    ws: Any,
    workbook_name: str,
    sheet_name: str,
    sanitize_str: Callable[[Any], str],
) -> tuple[list[dict[str, Any]], list[KpiAnomalyFinding], list[RunbookStep]]:
    """Parse a wide KPI sheet with Speed=0 Shutdown tagging & cleansed anomaly detection."""
    rows_iter = ws.iter_rows(values_only=True)
    header_row = next(rows_iter, None)
    if not header_row:
        return [], [], []

    date_labels = [_format_date_label(c) for c in header_row[5:]]

    # Pass 1: Read & sanitize all rows so we can build per-(machine_id, date) Shutdown map from Speed == 0
    parsed_rows: list[dict[str, Any]] = []
    shutdown_dates_by_machine: dict[str, set[str]] = {}
    has_speed_row: set[str] = set()

    for row_num, row in enumerate(rows_iter, start=2):
        if row is None or all(c is None or str(c).strip() == "" for c in row):
            continue
        obj_name = sanitize_str(row[1]) if len(row) > 1 else ""
        machine_id = sanitize_str(row[2]) if len(row) > 2 else ""
        variable = sanitize_str(row[3]) if len(row) > 3 else ""
        units = sanitize_str(row[4]) if len(row) > 4 else ""
        if not machine_id or not variable:
            continue

        raw_values = row[5:] if len(row) > 5 else ()
        date_vals: list[tuple[str, float]] = []
        for idx, raw_val in enumerate(raw_values):
            if idx >= len(date_labels) or not date_labels[idx]:
                continue
            if isinstance(raw_val, str) and raw_val.strip().startswith(("=", "+", "@")):
                sanitize_str(raw_val)  # strict formula rejection (SAIF-PIJ)
            num = _to_float_or_none(raw_val)
            if num is not None:
                date_vals.append((date_labels[idx], round(num, 3)))

        if not date_vals:
            continue

        var_lower = variable.lower()
        if "speed" in var_lower:
            has_speed_row.add(machine_id)
            sd = shutdown_dates_by_machine.setdefault(machine_id, set())
            for d_label, val in date_vals:
                if val <= 0.0:
                    sd.add(d_label)

        parsed_rows.append(
            {
                "row_num": row_num,
                "object_name": obj_name,
                "machine_id": machine_id,
                "variable": variable,
                "units": units,
                "date_vals": date_vals,
            }
        )

    # Fallback: if a machine has no Speed row, infer Shutdown where Mass Flow <= 1.0
    for item in parsed_rows:
        mid = item["machine_id"]
        if mid not in has_speed_row and "mass flow" in item["variable"].lower():
            sd = shutdown_dates_by_machine.setdefault(mid, set())
            for d_label, val in item["date_vals"]:
                if val <= 1.0:
                    sd.add(d_label)

    # Pass 2: Tag every point (RUNNING | SHUTDOWN | CLEANSED_OUTLIER) and evaluate anomalies strictly on RUNNING points
    series_list: list[dict[str, Any]] = []
    findings: list[KpiAnomalyFinding] = []

    for item in parsed_rows:
        row_num = item["row_num"]
        obj_name = item["object_name"]
        machine_id = item["machine_id"]
        variable = item["variable"]
        units = item["units"]
        var_lower = variable.lower()
        shutdown_dates = shutdown_dates_by_machine.get(machine_id, set())

        tagged_points: list[dict[str, Any]] = []
        running_points: list[dict[str, Any]] = []
        shutdown_count = 0
        outlier_count = 0

        for d_label, val in item["date_vals"]:
            if d_label in shutdown_dates or ("speed" in var_lower and val <= 0.0):
                state = "SHUTDOWN"
                shutdown_count += 1
            elif _is_physical_glitch(var_lower, val):
                state = "CLEANSED_OUTLIER"
                outlier_count += 1
            else:
                state = "RUNNING"

            pt = {"date": d_label, "value": val, "state": state}
            tagged_points.append(pt)
            if state == "RUNNING":
                running_points.append(pt)

        latest = tagged_points[-1]
        latest_state = latest["state"]

        # Compute baseline strictly on cleansed RUNNING points
        if running_points:
            base_vals = [p["value"] for p in running_points]
            mean_val = statistics.mean(base_vals)
            std_val = statistics.pstdev(base_vals) if len(base_vals) >= 2 else 0.0
        else:
            mean_val = 0.0
            std_val = 0.0

        # Evaluate anomalies strictly on recent RUNNING points (last 10 RUNNING readings)
        recent_running = running_points[-10:]
        severity = AnomalySeverity.NORMAL
        reason = "Shutdown period (cleansed)" if not recent_running else "Within normal operating band"
        worst_point = recent_running[-1] if recent_running else latest
        worst_z = 0.0

        if recent_running:
            worst_point = recent_running[-1]
            worst_z = ((worst_point["value"] - mean_val) / std_val) if std_val > 1e-6 else 0.0
            for p in recent_running:
                pz = ((p["value"] - mean_val) / std_val) if std_val > 1e-6 else 0.0
                if abs(pz) > abs(worst_z):
                    worst_z = pz
                    worst_point = p

            if "efficiency" in var_lower and (worst_point["value"] < 65.0 or worst_z <= -2.5):
                severity = AnomalySeverity.CRITICAL if worst_point["value"] < 60.0 or worst_z <= -3.0 else AnomalySeverity.WARNING
                reason = f"Polytropic efficiency drop while RUNNING ({worst_point['value']}% vs baseline {mean_val:.2f}%)"
            elif "temperature" in var_lower and (worst_point["value"] >= 138.0 or worst_z >= 2.5):
                severity = AnomalySeverity.CRITICAL if worst_point["value"] >= 140.0 or worst_z >= 3.0 else AnomalySeverity.WARNING
                reason = f"Elevated temperature while RUNNING ({worst_point['value']} {units} vs baseline {mean_val:.2f})"
            elif abs(worst_z) >= 3.0:
                severity = AnomalySeverity.CRITICAL
                reason = f"Severe deviation while RUNNING (z={worst_z:.2f}, val={worst_point['value']} vs mean {mean_val:.2f})"
            elif abs(worst_z) >= 2.0:
                severity = AnomalySeverity.WARNING
                reason = f"Moderate deviation while RUNNING (z={worst_z:.2f}, val={worst_point['value']} vs mean {mean_val:.2f})"

        citation = f"{workbook_name}#{sheet_name}!row:{row_num}@{worst_point['date']}"
        series_list.append(
            {
                "machine_id": machine_id,
                "object_name": obj_name,
                "variable": variable,
                "units": units,
                "latest_date": latest["date"],
                "latest_value": latest["value"],
                "latest_state": latest_state,
                "baseline_mean": round(mean_val, 3),
                "baseline_std": round(std_val, 3),
                "z_score": round(worst_z, 2),
                "severity": severity.value,
                "cleansing": {
                    "total_points": len(tagged_points),
                    "running_points": len(running_points),
                    "shutdown_points": shutdown_count,
                    "cleansed_outliers": outlier_count,
                },
                "points": tagged_points[-60:],
                "source_citation": citation,
            }
        )

        if severity != AnomalySeverity.NORMAL:
            findings.append(
                KpiAnomalyFinding(
                    machine_id=machine_id,
                    object_name=obj_name,
                    variable=variable,
                    units=units,
                    latest_date=worst_point["date"],
                    latest_value=worst_point["value"],
                    baseline_mean=round(mean_val, 3),
                    baseline_std=round(std_val, 3),
                    z_score=round(worst_z, 2),
                    severity=severity,
                    reason=reason,
                    source_citation=citation,
                )
            )

    return series_list, findings, COMPRESSOR_RUNBOOKS
