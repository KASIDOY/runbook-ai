"""Safe Excel (.xlsx) workbook ingestion with SAIF-PIJ & SAIF-EDH screening (SDD §3.1)."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import openpyxl
from pydantic import ValidationError

from app.models.schemas import KpiAnomalyFinding, RunbookStep, TelemetryReading
from app.services.wide_kpi_parser import is_wide_kpi_header, parse_wide_kpi_sheet

MAX_EXCEL_BYTES = 20 * 1024 * 1024
ZIP_MAGIC_PREFIX = b"PK\x03\x04"

REQUIRED_TELEMETRY_COLUMNS = (
    "machine_id",
    "recorded_at",
    "vibration_mm_s",
    "bearing_temp_c",
    "pressure_bar",
    "rpm",
)

REQUIRED_RUNBOOK_COLUMNS = (
    "runbook_id",
    "machine_type",
    "failure_mode",
    "step_order",
    "instruction",
)


class ExcelValidationError(ValueError):
    """Raised when an uploaded Excel workbook violates security or schema contracts."""


def _sanitize_cell_str(value: Any, text_guard: Callable[[str], str] | None = None) -> str:
    """Strip Excel formula prefixes (=, +, -, @) and run SAIF text screening."""
    raw = "" if value is None else str(value).strip()
    if raw and raw[0] in ("=", "+", "@"):
        raise ExcelValidationError("Active Excel formula/macro cell rejected for security (SAIF-PIJ).")
    if text_guard is not None and raw:
        return text_guard(raw)
    return raw


def _parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    raise ExcelValidationError(f"Invalid recorded_at timestamp value: {value!r}")


def parse_excel_workbook(
    raw_bytes: bytes,
    workbook_name: str,
    text_guard: Callable[[str], str] | None = None,
) -> tuple[str, list[TelemetryReading], list[RunbookStep]]:
    """Validate and parse an uploaded .xlsx workbook into TelemetryReading & RunbookStep rows."""
    if not workbook_name.lower().endswith(".xlsx"):
        raise ExcelValidationError("Only .xlsx Excel workbooks are permitted.")
    if not raw_bytes or len(raw_bytes) > MAX_EXCEL_BYTES:
        raise ExcelValidationError(f"Excel file size must be between 1 byte and {MAX_EXCEL_BYTES} bytes.")
    if not raw_bytes.startswith(ZIP_MAGIC_PREFIX):
        raise ExcelValidationError("Invalid .xlsx file signature (expected OOXML ZIP magic header).")

    digest = hashlib.sha256(raw_bytes).hexdigest()
    try:
        # Option A (Rule 13 RCA): Single-pass data_only=False strict static-values mode
        # guarantees active Excel formulas (=, +, @) are always visible and rejected.
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=False)
    except Exception as exc:
        raise ExcelValidationError(f"Unable to parse .xlsx workbook: {exc}") from exc

    telemetry_rows: list[TelemetryReading] = []
    runbook_rows: list[RunbookStep] = []

    try:
        sheet_names = {name.lower(): name for name in wb.sheetnames}

        if "telemetry" in sheet_names:
            ws = wb[sheet_names["telemetry"]]
            rows_iter = ws.iter_rows(values_only=True)
            header_row = next(rows_iter, None)
            if not header_row:
                raise ExcelValidationError("Sheet 'telemetry' is empty.")
            headers = [str(col).strip().lower() if col is not None else "" for col in header_row]
            missing = [col for col in REQUIRED_TELEMETRY_COLUMNS if col not in headers]
            if missing:
                raise ExcelValidationError(f"Sheet 'telemetry' missing required columns: {missing}")
            col_idx = {name: headers.index(name) for name in REQUIRED_TELEMETRY_COLUMNS}

            for row_num, row in enumerate(rows_iter, start=2):
                if row is None or all(cell is None or str(cell).strip() == "" for cell in row):
                    continue
                machine_id = _sanitize_cell_str(row[col_idx["machine_id"]], text_guard=text_guard)
                try:
                    telemetry_rows.append(
                        TelemetryReading(
                            machine_id=machine_id,
                            recorded_at=_parse_timestamp(row[col_idx["recorded_at"]]),
                            vibration_mm_s=float(row[col_idx["vibration_mm_s"]]),
                            bearing_temp_c=float(row[col_idx["bearing_temp_c"]]),
                            pressure_bar=float(row[col_idx["pressure_bar"]]),
                            rpm=float(row[col_idx["rpm"]]),
                            source_workbook=workbook_name,
                            source_row=row_num,
                        )
                    )
                except (ValidationError, TypeError, ValueError) as exc:
                    raise ExcelValidationError(
                        f"Invalid telemetry row {row_num}: {exc}"
                    ) from exc

        if "runbooks" in sheet_names:
            ws = wb[sheet_names["runbooks"]]
            rows_iter = ws.iter_rows(values_only=True)
            header_row = next(rows_iter, None)
            if not header_row:
                raise ExcelValidationError("Sheet 'runbooks' is empty.")
            headers = [str(col).strip().lower() if col is not None else "" for col in header_row]
            missing = [col for col in REQUIRED_RUNBOOK_COLUMNS if col not in headers]
            if missing:
                raise ExcelValidationError(f"Sheet 'runbooks' missing required columns: {missing}")
            col_idx = {name: headers.index(name) for name in REQUIRED_RUNBOOK_COLUMNS}

            for row_num, row in enumerate(rows_iter, start=2):
                if row is None or all(cell is None or str(cell).strip() == "" for cell in row):
                    continue
                runbook_id = _sanitize_cell_str(row[col_idx["runbook_id"]], text_guard=text_guard)
                machine_type = _sanitize_cell_str(row[col_idx["machine_type"]], text_guard=text_guard)
                failure_mode = _sanitize_cell_str(row[col_idx["failure_mode"]], text_guard=text_guard)
                instruction = _sanitize_cell_str(row[col_idx["instruction"]], text_guard=text_guard)
                try:
                    runbook_rows.append(
                        RunbookStep(
                            runbook_id=runbook_id,
                            machine_type=machine_type,
                            failure_mode=failure_mode,
                            step_order=int(row[col_idx["step_order"]]),
                            instruction=instruction,
                            source_citation=f"{workbook_name}#runbooks!row:{row_num}",
                        )
                    )
                except (ValidationError, TypeError, ValueError) as exc:
                    raise ExcelValidationError(
                        f"Invalid runbook row {row_num}: {exc}"
                    ) from exc

        if not telemetry_rows and not runbook_rows:
            raise ExcelValidationError("Workbook must contain at least one valid 'telemetry' or 'runbooks' row.")
    finally:
        wb.close()

    return digest, telemetry_rows, runbook_rows


def parse_excel_workbook_auto(
    raw_bytes: bytes,
    workbook_name: str,
    text_guard: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Auto-detect and parse either Standard (telemetry/runbooks) or Wide Plant KPI Excel workbooks."""
    if not workbook_name.lower().endswith(".xlsx"):
        raise ExcelValidationError("Only .xlsx Excel workbooks are permitted.")
    if not raw_bytes or len(raw_bytes) > MAX_EXCEL_BYTES:
        raise ExcelValidationError(f"Excel file size must be between 1 byte and {MAX_EXCEL_BYTES} bytes.")
    if not raw_bytes.startswith(ZIP_MAGIC_PREFIX):
        raise ExcelValidationError("Invalid .xlsx file signature (expected OOXML ZIP magic header).")

    digest = hashlib.sha256(raw_bytes).hexdigest()
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=False)
    except Exception as exc:
        raise ExcelValidationError(f"Unable to parse .xlsx workbook: {exc}") from exc

    try:
        sheet_names = {name.lower(): name for name in wb.sheetnames}
        if "telemetry" in sheet_names or "runbooks" in sheet_names:
            wb.close()
            _, t_rows, r_rows = parse_excel_workbook(raw_bytes, workbook_name, text_guard=text_guard)
            return {
                "format": "standard",
                "digest": digest,
                "telemetry": t_rows,
                "runbooks": r_rows,
                "kpi_series": [],
                "kpi_findings": [],
            }

        # Check for Wide Plant KPI format (Report | Object | Group | Variable | Units | <dates>...)
        for sname in wb.sheetnames:
            ws = wb[sname]
            first_row = next(ws.iter_rows(values_only=True), None)
            if not first_row:
                continue
            headers = [str(c).strip().lower() if c is not None else "" for c in first_row]
            if is_wide_kpi_header(headers):
                series, kpi_findings, default_runbooks = parse_wide_kpi_sheet(
                    ws=ws,
                    workbook_name=workbook_name,
                    sheet_name=sname,
                    sanitize_str=lambda v: _sanitize_cell_str(v, text_guard=text_guard),
                )
                return {
                    "format": "wide_kpi",
                    "digest": digest,
                    "telemetry": [],
                    "runbooks": default_runbooks,
                    "kpi_series": series,
                    "kpi_findings": kpi_findings,
                }
        raise ExcelValidationError(
            "Workbook must contain 'telemetry'/'runbooks' sheets or a Wide KPI sheet (Report, Object, Group, Variable, Units, <dates>...)."
        )
    finally:
        wb.close()
