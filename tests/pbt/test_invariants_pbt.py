"""Generative Property-Based Tests (Hypothesis) for svc-04-runbook-ai (SDD §9)."""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given, strategies as st

from agent.guardrails import after_model_callback, enforce_url_allowlist, tokenize_pii_and_secrets
from app.models.schemas import AnomalySeverity, TelemetryReading, TicketProposal
from app.services.anomaly_detector import classify_metric_severity
from app.services.repository import RunbookRepository


@given(
    warn=st.floats(min_value=0.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    delta=st.floats(min_value=0.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    observed=st.floats(min_value=0.0, max_value=1500.0, allow_nan=False, allow_infinity=False),
)
def test_pbt_anomaly_severity_monotonicity(warn: float, delta: float, observed: float) -> None:
    crit = warn + delta
    severity = classify_metric_severity(observed_value=observed, warning_limit=warn, critical_limit=crit)
    if observed >= crit:
        assert severity == AnomalySeverity.CRITICAL
    elif observed >= warn:
        assert severity == AnomalySeverity.WARNING
    else:
        assert severity == AnomalySeverity.NORMAL


@given(
    machine_id=st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-", min_size=2, max_size=24),
    vibration=st.floats(min_value=0.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    temp=st.floats(min_value=-40.0, max_value=400.0, allow_nan=False, allow_infinity=False),
    pressure=st.floats(min_value=0.0, max_value=1000.0, allow_nan=False, allow_infinity=False),
    rpm=st.floats(min_value=0.0, max_value=50000.0, allow_nan=False, allow_infinity=False),
    row_num=st.integers(min_value=2, max_value=100000),
)
def test_pbt_telemetry_pydantic_roundtrip(
    machine_id: str,
    vibration: float,
    temp: float,
    pressure: float,
    rpm: float,
    row_num: int,
) -> None:
    reading = TelemetryReading(
        machine_id=machine_id,
        recorded_at=datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc),
        vibration_mm_s=vibration,
        bearing_temp_c=temp,
        pressure_bar=pressure,
        rpm=rpm,
        source_workbook="telemetry.xlsx",
        source_row=row_num,
    )
    restored = TelemetryReading.model_validate_json(reading.model_dump_json())
    assert restored == reading


@given(
    local_part=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=3, max_size=12),
    domain=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=3, max_size=10),
    host=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=4, max_size=12),
)
def test_pbt_zero_pii_and_untrusted_url_leakage(local_part: str, domain: str, host: str) -> None:
    email = f"{local_part}@{domain}.com"
    untrusted_url = f"https://{host}.untrusted.tld/exfil"
    payload = f"Engineer {email} see ![img]({untrusted_url})"
    scrubbed = after_model_callback(payload)
    assert email not in scrubbed
    assert untrusted_url not in scrubbed
    assert "[DLP_TOKEN_EMAIL]" in tokenize_pii_and_secrets(payload)
    assert "[BLOCKED_UNTRUSTED_URL]" in enforce_url_allowlist(payload)


@given(
    idem_key=st.text(alphabet="abcdef0123456789-", min_size=6, max_size=32),
    retries=st.integers(min_value=2, max_value=6),
)
def test_pbt_hitl_ticket_idempotency_invariant(idem_key: str, retries: int) -> None:
    repo = RunbookRepository(max_tickets_per_hour=5)
    proposal = TicketProposal(
        proposal_id="TKT-PROP-PBT01",
        machine_id="PUMP-99",
        severity=AnomalySeverity.CRITICAL,
        anomaly_summary="High vibration breach",
        recommended_runbook_id="RB-VIB-01",
        requested_by="eng@pantana.altostrat.com",
    )
    repo.save_ticket_proposal(proposal)

    ticket_ids = set()
    for _ in range(retries):
        record, _created = repo.approve_ticket_proposal(
            proposal_id=proposal.proposal_id,
            approver_email="eng@pantana.altostrat.com",
            idempotency_key=idem_key,
        )
        ticket_ids.add(record.ticket_id)
    assert len(ticket_ids) == 1
