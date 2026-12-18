"""Data persistence & HITL ticket repository with idempotency and rate caps (SDD §4.2)."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app.models.schemas import (
    KpiAnomalyFinding,
    RunbookStep,
    TelemetryReading,
    TicketProposal,
    TicketRecord,
)


class RateLimitExceededError(RuntimeError):
    """Raised when a user exceeds the deterministic hourly maintenance ticket cap."""


class ProposalNotFoundError(KeyError):
    """Raised when a HITL ticket proposal ID does not exist."""


class UpstreamUnavailableError(RuntimeError):
    """Raised when the database dependency is unavailable (triggers WAF 503 Degraded Mode)."""


class RunbookRepository:
    """Thread-safe repository backing telemetry, runbooks, HITL proposals, and idempotent tickets."""

    def __init__(self, max_tickets_per_hour: int = 5) -> None:
        self._lock = threading.Lock()
        self._max_tickets_per_hour = max_tickets_per_hour
        self._healthy = True
        self._telemetry: dict[tuple[str, int], TelemetryReading] = {}
        self._runbooks: dict[tuple[str, int], RunbookStep] = {}
        self._kpi_series: list[dict[str, Any]] = []
        self._kpi_findings: list[KpiAnomalyFinding] = []
        self._proposals: dict[str, TicketProposal] = {}
        self._tickets_by_idempotency_key: dict[str, TicketRecord] = {}
        self._user_ticket_timestamps: dict[str, list[datetime]] = {}

    def set_healthy(self, healthy: bool) -> None:
        """Toggle simulated upstream DB availability for circuit-breaker / degraded-mode tests."""
        with self._lock:
            self._healthy = healthy

    def check_health(self) -> bool:
        with self._lock:
            return self._healthy

    def _ensure_healthy(self) -> None:
        if not self._healthy:
            raise UpstreamUnavailableError("Cloud SQL PostgreSQL dependency is currently unavailable.")

    def upsert_workbook_data(
        self,
        workbook_sha256: str,
        telemetry: list[TelemetryReading],
        runbooks: list[RunbookStep],
    ) -> tuple[int, int]:
        """Atomically upsert telemetry & runbook rows keyed by (workbook_sha256, row/step)."""
        with self._lock:
            self._ensure_healthy()
            for row in telemetry:
                self._telemetry[(workbook_sha256, row.source_row)] = row
            for idx, step in enumerate(runbooks, start=1):
                self._runbooks[(workbook_sha256, idx)] = step
            return len(telemetry), len(runbooks)

    def upsert_kpi_data(
        self,
        workbook_sha256: str,
        series: list[dict[str, Any]],
        findings: list[KpiAnomalyFinding],
        runbooks: list[RunbookStep],
    ) -> tuple[int, int]:
        """Store wide plant KPI time-series, findings, and grounded runbooks."""
        with self._lock:
            self._ensure_healthy()
            self._kpi_series = list(series)
            self._kpi_findings = list(findings)
            for idx, step in enumerate(runbooks, start=1):
                self._runbooks[(workbook_sha256, idx)] = step
            return len(series), len(runbooks)

    def get_kpi_series(self, machine_id: str = "") -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_healthy()
            if not machine_id:
                return list(self._kpi_series)
            target = machine_id.strip().lower()
            return [s for s in self._kpi_series if s["machine_id"].lower() == target]

    def get_kpi_findings(self, machine_id: str = "") -> list[KpiAnomalyFinding]:
        with self._lock:
            self._ensure_healthy()
            if not machine_id:
                return list(self._kpi_findings)
            target = machine_id.strip().lower()
            return [f for f in self._kpi_findings if f.machine_id.lower() == target]

    def list_tickets(self) -> list[TicketRecord]:
        with self._lock:
            self._ensure_healthy()
            return list(self._tickets_by_idempotency_key.values())

    def list_machines(self) -> list[str]:
        with self._lock:
            self._ensure_healthy()
            names = {r.machine_id for r in self._telemetry.values()}
            names.update(s["machine_id"] for s in self._kpi_series)
            return sorted(names)

    def get_readings(self, machine_id: str = "") -> list[TelemetryReading]:
        with self._lock:
            self._ensure_healthy()
            rows = list(self._telemetry.values())
            if machine_id:
                target = machine_id.strip().lower()
                rows = [r for r in rows if r.machine_id.lower() == target]
            return sorted(rows, key=lambda r: (r.machine_id, r.recorded_at))

    def search_runbooks(self, query: str, machine_type: str = "", top_k: int = 5) -> list[RunbookStep]:
        with self._lock:
            self._ensure_healthy()
            tokens = {t for t in query.lower().split() if len(t) >= 3}
            scored: list[tuple[int, RunbookStep]] = []
            for step in self._runbooks.values():
                if machine_type and machine_type.lower() not in step.machine_type.lower():
                    continue
                haystack = f"{step.failure_mode} {step.machine_type} {step.instruction}".lower()
                score = sum(1 for tok in tokens if tok in haystack)
                if score > 0 or not tokens:
                    scored.append((score, step))
            scored.sort(key=lambda item: (-item[0], item[1].runbook_id, item[1].step_order))
            return [item[1] for item in scored[:top_k]]

    def save_ticket_proposal(self, proposal: TicketProposal) -> None:
        with self._lock:
            self._ensure_healthy()
            self._proposals[proposal.proposal_id] = proposal

    def approve_ticket_proposal(
        self,
        proposal_id: str,
        approver_email: str,
        idempotency_key: str,
    ) -> tuple[TicketRecord, bool]:
        """Idempotently persist a HITL-approved ticket enforcing hourly per-user rate caps."""
        if not idempotency_key or not idempotency_key.strip():
            raise ValueError("X-Idempotency-Key header is required.")
        with self._lock:
            self._ensure_healthy()
            if idempotency_key in self._tickets_by_idempotency_key:
                return self._tickets_by_idempotency_key[idempotency_key], False

            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                raise ProposalNotFoundError(f"Ticket proposal '{proposal_id}' not found.")

            now = datetime.now(timezone.utc)
            cutoff = now - timedelta(hours=1)
            recent = [ts for ts in self._user_ticket_timestamps.get(approver_email, []) if ts >= cutoff]
            if len(recent) >= self._max_tickets_per_hour:
                raise RateLimitExceededError(
                    f"Hourly ticket cap ({self._max_tickets_per_hour}/hour) exceeded for caller."
                )

            record = TicketRecord(
                ticket_id=f"TKT-{uuid.uuid4().hex[:8].upper()}",
                proposal_id=proposal.proposal_id,
                machine_id=proposal.machine_id,
                severity=proposal.severity,
                anomaly_summary=proposal.anomaly_summary,
                recommended_runbook_id=proposal.recommended_runbook_id,
                approved_by=approver_email,
                idempotency_key=idempotency_key,
                created_at=now,
            )
            self._tickets_by_idempotency_key[idempotency_key] = record
            recent.append(now)
            self._user_ticket_timestamps[approver_email] = recent
            return record, True
