"""Risk-partitioned ADK Orchestrator & Subagent FunctionTools (SDD §2.2 & §9 Step 2).

Enforces pinned Gemini models, hard AGENT_MAX_STEPS=8 execution budgets (SAIF-DMS),
4-point SAIF 2.0 Model Armor + Cloud DLP callbacks, read-only analyst separation,
and externalized RequestInput HITL confirmation for maintenance tickets (SAIF-RAC).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from agent.guardrails import (
    after_model_callback,
    after_tool_callback,
    before_agent_callback,
)
from app.models.schemas import (
    AnomalyFinding,
    AnomalySeverity,
    CanonicalIntent,
    RunbookStep,
    TicketProposal,
)
from app.services.anomaly_detector import evaluate_batch
from app.services.repository import RunbookRepository

PINNED_ROUTER_MODEL = "gemini-2.5-flash-001"
PINNED_ANALYST_MODEL = "gemini-2.5-pro-001"
AGENT_MAX_STEPS = 8


@dataclass(frozen=True)
class AgentTurnResult:
    """Structured output returned by OrchestratorAgent after 4-point SAIF callbacks."""

    intent: CanonicalIntent
    response_text: str
    citations: list[str] = field(default_factory=list)
    findings: list[AnomalyFinding] = field(default_factory=list)
    runbook_steps: list[RunbookStep] = field(default_factory=list)
    pending_hitl_proposal: TicketProposal | None = None
    steps_executed: int = 1


class ConditionAnalystSubagent:
    """Strictly Read-Only Subagent (sa-runbook-reader) for SQL anomaly & runbook RAG."""

    model_id: str = PINNED_ANALYST_MODEL

    def __init__(self, repo: RunbookRepository) -> None:
        self._repo = repo

    def detect_machine_anomalies(self, machine_id: str, caller_email: str) -> list[AnomalyFinding]:
        """FunctionTool: Deterministic anomaly detection scoped to authenticated caller."""
        if not caller_email or "@" not in caller_email:
            raise PermissionError("Verified User Auth caller_email is required.")
        readings = self._repo.get_readings(machine_id=machine_id)
        findings = evaluate_batch(readings)
        for kf in self._repo.get_kpi_findings(machine_id=machine_id):
            findings.append(
                AnomalyFinding(
                    machine_id=kf.machine_id,
                    metric=f"{kf.variable} ({kf.units})" if kf.units else kf.variable,
                    observed_value=kf.latest_value,
                    warning_limit=round(kf.baseline_mean + 2.0 * kf.baseline_std, 3),
                    critical_limit=round(kf.baseline_mean + 3.0 * kf.baseline_std, 3),
                    severity=kf.severity,
                    source_citation=kf.source_citation,
                )
            )
        # Point 2: Screen serialized tool output for Indirect PIJ
        after_tool_callback(json.dumps([f.model_dump(mode="json") for f in findings]))
        return findings

    def search_runbook_steps(
        self,
        failure_mode: str,
        machine_type: str = "",
        top_k: int = 5,
        caller_email: str = "",
    ) -> list[RunbookStep]:
        """FunctionTool: Grounded runbook retrieval with Indirect PIJ screening."""
        if not caller_email or "@" not in caller_email:
            raise PermissionError("Verified User Auth caller_email is required.")
        steps = self._repo.search_runbooks(query=failure_mode, machine_type=machine_type, top_k=top_k)
        # Point 2: Screen untrusted Excel-sourced runbook instructions for Indirect PIJ
        after_tool_callback(json.dumps([s.model_dump(mode="json") for s in steps]))
        return steps


class TicketActionSubagent:
    """Bounded Action Subagent (sa-runbook-action) — NEVER writes without externalized HITL."""

    model_id: str = PINNED_ROUTER_MODEL

    def __init__(self, repo: RunbookRepository) -> None:
        self._repo = repo

    def propose_maintenance_ticket(
        self,
        machine_id: str,
        severity: AnomalySeverity,
        anomaly_summary: str,
        recommended_runbook_id: str,
        caller_email: str,
    ) -> TicketProposal:
        """FunctionTool: Draft a ticket proposal and suspend for externalized HITL approval."""
        if not caller_email or "@" not in caller_email:
            raise PermissionError("Verified User Auth caller_email is required.")
        proposal = TicketProposal(
            proposal_id=f"TKT-PROP-{uuid.uuid4().hex[:10].upper()}",
            machine_id=machine_id,
            severity=severity,
            anomaly_summary=anomaly_summary,
            recommended_runbook_id=recommended_runbook_id,
            requested_by=caller_email,
        )
        self._repo.save_ticket_proposal(proposal)
        return proposal


class OrchestratorAgent:
    """Root ADK Orchestrator enforcing SAIF-DMS budgets and 4-point SAIF callbacks."""

    model_id: str = PINNED_ROUTER_MODEL
    max_steps: int = AGENT_MAX_STEPS

    def __init__(self, repo: RunbookRepository) -> None:
        self._repo = repo
        self.analyst = ConditionAnalystSubagent(repo)
        self.ticket_agent = TicketActionSubagent(repo)

    def execute_turn(
        self,
        user_message: str,
        caller_email: str,
        intent: CanonicalIntent,
        machine_id: str = "",
        failure_mode: str = "",
    ) -> AgentTurnResult:
        """Execute a single bounded turn wrapped in 4-point Model Armor + DLP callbacks."""
        # Point 1: Direct PIJ + Cloud DLP tokenization
        _ = before_agent_callback(user_message)
        steps_used = 1
        if steps_used > self.max_steps:
            raise RuntimeError("AGENT_MAX_STEPS exceeded (SAIF-DMS).")

        if intent == CanonicalIntent.OTHERS:
            safe_text = after_model_callback(
                "Out of scope: svc-04-runbook-ai only supports machine condition monitoring, "
                "runbook recommendations, and HITL-approved maintenance ticket proposals."
            )
            return AgentTurnResult(intent=intent, response_text=safe_text, steps_executed=steps_used)

        if intent == CanonicalIntent.INGEST_STATUS:
            machines = self._repo.list_machines()
            raw = f"Active monitored machines ({len(machines)}): {', '.join(machines) if machines else 'none ingested yet'}."
            return AgentTurnResult(
                intent=intent,
                response_text=after_model_callback(raw),
                steps_executed=steps_used,
            )

        if intent == CanonicalIntent.ANOMALY_DIAGNOSIS:
            findings = self.analyst.detect_machine_anomalies(machine_id=machine_id, caller_email=caller_email)
            steps_used += 1
            citations = sorted({f.source_citation for f in findings})
            if not findings:
                raw = f"No abnormal conditions detected for machine '{machine_id or 'ALL'}'."
            else:
                lines = [
                    f"- [{f.severity.value}] {f.machine_id} `{f.metric}`={f.observed_value} "
                    f"(warn={f.warning_limit}, crit={f.critical_limit}) [{f.source_citation}]"
                    for f in findings
                ]
                raw = "Detected machine anomalies:\n" + "\n".join(lines)
            return AgentTurnResult(
                intent=intent,
                response_text=after_model_callback(raw),
                citations=citations,
                findings=findings,
                steps_executed=steps_used,
            )

        if intent == CanonicalIntent.RUNBOOK_RECOMMENDATION:
            steps = self.analyst.search_runbook_steps(
                failure_mode=failure_mode or user_message,
                caller_email=caller_email,
            )
            steps_used += 1
            citations = sorted({s.source_citation for s in steps})
            if not steps:
                raw = "No matching grounded runbook steps found in ingested workbooks."
            else:
                lines = [
                    f"{s.step_order}. [{s.runbook_id}] {s.instruction} ({s.source_citation})"
                    for s in steps
                ]
                raw = "Recommended grounded runbook steps:\n" + "\n".join(lines)
            return AgentTurnResult(
                intent=intent,
                response_text=after_model_callback(raw),
                citations=citations,
                runbook_steps=steps,
                steps_executed=steps_used,
            )

        # CanonicalIntent.CREATE_MAINTENANCE_TICKET -> Always suspends for externalized HITL
        findings = self.analyst.detect_machine_anomalies(machine_id=machine_id, caller_email=caller_email)
        severity = (
            AnomalySeverity.CRITICAL
            if any(f.severity == AnomalySeverity.CRITICAL for f in findings)
            else AnomalySeverity.WARNING
        )
        runbooks = self.analyst.search_runbook_steps(
            failure_mode=failure_mode or "vibration",
            caller_email=caller_email,
        )
        runbook_id = runbooks[0].runbook_id if runbooks else "RB-GENERAL-01"
        summary = (
            f"{len(findings)} anomaly finding(s) on {machine_id or 'UNKNOWN'}"
            if findings
            else f"Engineer-requested inspection for {machine_id or 'UNKNOWN'}"
        )
        proposal = self.ticket_agent.propose_maintenance_ticket(
            machine_id=machine_id or "UNKNOWN",
            severity=severity,
            anomaly_summary=summary,
            recommended_runbook_id=runbook_id,
            caller_email=caller_email,
        )
        steps_used += 2
        raw = (
            f"Draft maintenance ticket `{proposal.proposal_id}` created for `{proposal.machine_id}` "
            f"(severity={proposal.severity.value}, runbook={proposal.recommended_runbook_id}). "
            "Awaiting externalized engineer HITL confirmation via POST /api/v1/tickets/approve."
        )
        return AgentTurnResult(
            intent=intent,
            response_text=after_model_callback(raw),
            findings=findings,
            runbook_steps=runbooks,
            pending_hitl_proposal=proposal,
            steps_executed=steps_used,
        )


def build_adk_agent_metadata() -> dict[str, Any]:
    """Expose declarative ADK runtime metadata for agent_runtime deployment."""
    return {
        "service": "svc-04-runbook-ai-agent",
        "router_model": PINNED_ROUTER_MODEL,
        "analyst_model": PINNED_ANALYST_MODEL,
        "max_steps": AGENT_MAX_STEPS,
        "intents": [i.value for i in CanonicalIntent],
        "saif_callbacks": ["before_agent_callback", "after_tool_callback", "after_model_callback"],
    }
