"""Canonical Pydantic data contracts for svc-04-runbook-ai (SDD §2.4)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class AnomalySeverity(str, Enum):
    """Deterministic machine anomaly severity levels."""

    NORMAL = "NORMAL"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class CanonicalIntent(str, Enum):
    """MECE intent topology for OrchestratorAgent (SDD §2.2)."""

    INGEST_STATUS = "INGEST_STATUS"
    ANOMALY_DIAGNOSIS = "ANOMALY_DIAGNOSIS"
    RUNBOOK_RECOMMENDATION = "RUNBOOK_RECOMMENDATION"
    CREATE_MAINTENANCE_TICKET = "CREATE_MAINTENANCE_TICKET"
    OTHERS = "OTHERS"


class TelemetryReading(BaseModel):
    """Single validated machine condition reading parsed from an Excel workbook."""

    machine_id: str = Field(..., min_length=2, max_length=64)
    recorded_at: datetime
    vibration_mm_s: float = Field(..., ge=0.0, le=500.0)
    bearing_temp_c: float = Field(..., ge=-40.0, le=400.0)
    pressure_bar: float = Field(..., ge=0.0, le=1000.0)
    rpm: float = Field(..., ge=0.0, le=50000.0)
    source_workbook: str = Field(..., min_length=1, max_length=255)
    source_row: int = Field(..., ge=2)


class AnomalyThreshold(BaseModel):
    """Per-metric warning and critical thresholds for deterministic anomaly evaluation."""

    metric: Literal["vibration_mm_s", "bearing_temp_c", "pressure_bar", "rpm"]
    warning_limit: float = Field(..., ge=0.0)
    critical_limit: float = Field(..., ge=0.0)


class AnomalyFinding(BaseModel):
    """Deterministic anomaly finding with source workbook/row citation."""

    machine_id: str
    metric: str
    observed_value: float
    warning_limit: float
    critical_limit: float
    severity: AnomalySeverity
    source_citation: str


class RunbookStep(BaseModel):
    """Grounded SOP runbook step retrieved from ingested Excel runbooks."""

    runbook_id: str = Field(..., min_length=2, max_length=64)
    machine_type: str = Field(..., min_length=2, max_length=64)
    failure_mode: str = Field(..., min_length=2, max_length=128)
    step_order: int = Field(..., ge=1)
    instruction: str = Field(..., min_length=5, max_length=2000)
    source_citation: str = Field(..., min_length=1, max_length=255)


class TicketProposal(BaseModel):
    """Draft maintenance ticket awaiting externalized HITL engineer confirmation (SAIF-RAC)."""

    proposal_id: str = Field(..., min_length=4, max_length=128)
    machine_id: str = Field(..., min_length=2, max_length=64)
    severity: AnomalySeverity
    anomaly_summary: str = Field(..., min_length=5, max_length=1000)
    recommended_runbook_id: str = Field(..., min_length=2, max_length=64)
    requested_by: str = Field(..., min_length=3, max_length=255)


class TicketApprovalRequest(BaseModel):
    """Signed externalized HITL confirmation payload for POST /api/v1/tickets/approve."""

    proposal_id: str = Field(..., min_length=4, max_length=128)
    approved: bool
    reviewer_note: str = Field(default="", max_length=500)


class TicketRecord(BaseModel):
    """Persisted idempotent maintenance ticket."""

    ticket_id: str
    proposal_id: str
    machine_id: str
    severity: AnomalySeverity
    anomaly_summary: str
    recommended_runbook_id: str
    approved_by: str
    idempotency_key: str
    created_at: datetime


class KpiSeriesPoint(BaseModel):
    """Single timestamped KPI measurement from a wide plant performance workbook."""

    date: str
    value: float


class KpiAnomalyFinding(BaseModel):
    """Deterministic anomaly finding for wide plant KPI time-series workbooks."""

    machine_id: str
    object_name: str
    variable: str
    units: str
    latest_date: str
    latest_value: float
    baseline_mean: float
    baseline_std: float
    z_score: float
    severity: AnomalySeverity
    reason: str
    source_citation: str


class ExcelIngestSummary(BaseModel):
    """Response contract for POST /api/v1/excel/ingest."""

    workbook_name: str
    workbook_sha256: str
    workbook_format: str = "standard"
    telemetry_rows_upserted: int
    runbook_rows_upserted: int
    anomalies_detected: int
    machines: list[str] = Field(default_factory=list)


class ChatRequest(BaseModel):
    """Request contract for POST /api/v1/chat/stream."""

    session_id: str = Field(..., min_length=3, max_length=128)
    message: str = Field(..., min_length=1, max_length=4000)


class DegradedResponse(BaseModel):
    """WAF Pillar 3 / Rule 13 transparent degraded-mode error contract (zero fake data)."""

    status: Literal["UPSTREAM_UNAVAILABLE_DEGRADED"] = "UPSTREAM_UNAVAILABLE_DEGRADED"
    detail: str
    as_of_timestamp: str
