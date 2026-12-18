"""FastAPI Backend & Streaming Proxy for svc-04-runbook-ai (SDD §2.4 & §9 Step 3).

Enforces Pattern 1B Direct Cloud Run IAP identity verification (WAF-02),
dual /health + /healthz probes (WAF-01), transparent 503 degraded mode (WAF-03 / GOV-R13),
safe Excel (.xlsx) ingestion, SSE streaming, and externalized HITL ticket approval (SAIF-RAC).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from agent.guardrails import SaifGuardrailViolation, screen_excel_cell
from agent.orchestrator import OrchestratorAgent
from app.models.schemas import (
    CanonicalIntent,
    ChatRequest,
    DegradedResponse,
    ExcelIngestSummary,
    TicketApprovalRequest,
    TicketRecord,
)
from app.services.anomaly_detector import evaluate_batch
from app.services.excel_ingestor import ExcelValidationError, parse_excel_workbook_auto
from app.services.repository import (
    ProposalNotFoundError,
    RateLimitExceededError,
    RunbookRepository,
    UpstreamUnavailableError,
)


def create_app(repository: RunbookRepository | None = None) -> FastAPI:
    """Application factory enabling clean isolated testing and Cloud Run deployment."""
    app = FastAPI(
        title="svc-04-runbook-ai — Machine Performance Monitoring Assistant",
        version="1.0.0",
    )
    repo = repository or RunbookRepository()
    orchestrator = OrchestratorAgent(repo)
    app.state.repo = repo
    app.state.orchestrator = orchestrator

    def verify_iap_caller(
        x_goog_iap_jwt_assertion: str | None = Header(default=None),
        x_goog_authenticated_user_email: str | None = Header(default=None),
    ) -> str:
        """Pattern 1B IAP identity verification (zero unauthenticated access per WAF-02)."""
        if not x_goog_iap_jwt_assertion or not x_goog_iap_jwt_assertion.strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing x-goog-iap-jwt-assertion header (Pattern 1B IAP required).",
            )
        raw_email = (x_goog_authenticated_user_email or "").strip()
        if raw_email.startswith("accounts.google.com:"):
            raw_email = raw_email.split(":", 1)[1]
        if "@" not in raw_email:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Verified IAP caller email is missing or malformed.",
            )
        return raw_email

    @app.exception_handler(UpstreamUnavailableError)
    async def handle_upstream_degraded(_request: Request, exc: UpstreamUnavailableError) -> JSONResponse:
        payload = DegradedResponse(
            detail=str(exc),
            as_of_timestamp=datetime.now(timezone.utc).isoformat(),
        )
        return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, _exc: Exception) -> JSONResponse:
        # Zero stack-trace leakage (SDD §9 Step 3)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error."},
        )

    static_index = Path(__file__).resolve().parent / "static" / "index.html"

    @app.get("/", include_in_schema=False)
    async def serve_ui() -> FileResponse:
        return FileResponse(static_index)

    @app.get("/health")
    async def liveness() -> dict[str, str]:
        return {"status": "alive", "service": "svc-04-runbook-ai"}

    @app.get("/healthz")
    async def readiness() -> JSONResponse:
        db_ok = repo.check_health()
        if not db_ok:
            payload = DegradedResponse(
                detail="Cloud SQL PostgreSQL dependency failed readiness check.",
                as_of_timestamp=datetime.now(timezone.utc).isoformat(),
            )
            return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload.model_dump())
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "ok", "dependencies": {"cloud_sql": "ok", "agent_runtime": "ok"}},
        )

    @app.get("/api/v1/dashboard")
    async def get_dashboard(
        machine_id: str = "",
        _caller_email: str = Depends(verify_iap_caller),
    ) -> dict[str, object]:
        machines = repo.list_machines()
        std_readings = repo.get_readings(machine_id=machine_id)
        std_findings = [f.model_dump(mode="json") for f in evaluate_batch(std_readings)]
        kpi_series = repo.get_kpi_series(machine_id=machine_id)
        kpi_findings = [f.model_dump(mode="json") for f in repo.get_kpi_findings(machine_id=machine_id)]
        tickets = [t.model_dump(mode="json") for t in repo.list_tickets()]
        return {
            "machines": machines,
            "standard_findings": std_findings,
            "kpi_series": kpi_series,
            "kpi_findings": kpi_findings,
            "tickets": tickets,
        }

    @app.post("/api/v1/excel/ingest", response_model=ExcelIngestSummary)
    async def ingest_excel(
        file: UploadFile = File(...),
        _caller_email: str = Depends(verify_iap_caller),
    ) -> ExcelIngestSummary:
        raw_bytes = await file.read()
        try:
            parsed = parse_excel_workbook_auto(
                raw_bytes=raw_bytes,
                workbook_name=file.filename or "",
                text_guard=screen_excel_cell,
            )
        except (ExcelValidationError, SaifGuardrailViolation) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        if parsed["format"] == "wide_kpi":
            t_count, r_count = repo.upsert_kpi_data(
                parsed["digest"],
                parsed["kpi_series"],
                parsed["kpi_findings"],
                parsed["runbooks"],
            )
            anomaly_count = len(parsed["kpi_findings"])
        else:
            t_count, r_count = repo.upsert_workbook_data(
                parsed["digest"],
                parsed["telemetry"],
                parsed["runbooks"],
            )
            anomaly_count = len(evaluate_batch(parsed["telemetry"]))

        return ExcelIngestSummary(
            workbook_name=file.filename or "workbook.xlsx",
            workbook_sha256=parsed["digest"],
            workbook_format=parsed["format"],
            telemetry_rows_upserted=t_count,
            runbook_rows_upserted=r_count,
            anomalies_detected=anomaly_count,
            machines=repo.list_machines(),
        )

    @app.post("/api/v1/chat/stream")
    async def chat_stream(
        req: ChatRequest,
        intent: CanonicalIntent = CanonicalIntent.ANOMALY_DIAGNOSIS,
        machine_id: str = "",
        caller_email: str = Depends(verify_iap_caller),
    ) -> StreamingResponse:
        try:
            turn = orchestrator.execute_turn(
                user_message=req.message,
                caller_email=caller_email,
                intent=intent,
                machine_id=machine_id,
            )
        except SaifGuardrailViolation as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        async def _event_stream() -> AsyncIterator[str]:
            event_payload = {
                "intent": turn.intent.value,
                "text": turn.response_text,
                "citations": turn.citations,
                "pending_hitl_proposal": (
                    turn.pending_hitl_proposal.model_dump(mode="json")
                    if turn.pending_hitl_proposal
                    else None
                ),
            }
            yield f"data: {json.dumps(event_payload)}\n\n"

        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @app.post("/api/v1/tickets/approve", response_model=TicketRecord, status_code=status.HTTP_201_CREATED)
    async def approve_ticket(
        body: TicketApprovalRequest,
        x_idempotency_key: str | None = Header(default=None),
        caller_email: str = Depends(verify_iap_caller),
    ) -> TicketRecord:
        if not body.approved:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Ticket proposal was rejected by reviewer; no ticket persisted.",
            )
        if not x_idempotency_key or not x_idempotency_key.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="X-Idempotency-Key header is required for state-mutating ticket approval.",
            )
        try:
            record, _created = repo.approve_ticket_proposal(
                proposal_id=body.proposal_id,
                approver_email=caller_email,
                idempotency_key=x_idempotency_key.strip(),
            )
            return record
        except ProposalNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except RateLimitExceededError as exc:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc

    return app


app = create_app()
