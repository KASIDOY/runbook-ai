---
spec_id: SPEC-20261218-SVC-04-RUNBOOK-AI
repo: KASIDOY/runbook-ai
spec_kind: FEATURE
workload_type: Hybrid
lifecycle_status: PROPOSED
owner_id: group-demo-04
owner_email: group-demo-04@pantana.altostrat.com
services:
  - svc-04-runbook-ai
  - svc-04-runbook-ai-agent
apis:
  - id: runbook-health-v1
    service_id: svc-04-runbook-ai
    method: GET
    path: /health
    version: v1
    is_public: false
    latency_budget_ms: 100
    criticality: HIGH
  - id: runbook-healthz-v1
    service_id: svc-04-runbook-ai
    method: GET
    path: /healthz
    version: v1
    is_public: false
    latency_budget_ms: 250
    criticality: HIGH
  - id: runbook-dashboard-v1
    service_id: svc-04-runbook-ai
    method: GET
    path: /api/v1/dashboard
    version: v1
    is_public: false
    latency_budget_ms: 300
    criticality: HIGH
  - id: runbook-excel-ingest-v1
    service_id: svc-04-runbook-ai
    method: POST
    path: /api/v1/excel/ingest
    version: v1
    is_public: false
    latency_budget_ms: 2500
    criticality: HIGH
  - id: runbook-chat-stream-v1
    service_id: svc-04-runbook-ai
    method: POST
    path: /api/v1/chat/stream
    version: v1
    is_public: false
    latency_budget_ms: 1500
    criticality: HIGH
  - id: runbook-ticket-approve-v1
    service_id: svc-04-runbook-ai
    method: POST
    path: /api/v1/tickets/approve
    version: v1
    is_public: false
    latency_budget_ms: 500
    criticality: CRITICAL
calls_apis:
  - service_id: svc-04-runbook-ai
    api_id: runbook-chat-stream-v1
    call_mode: SYNC_HTTP
    criticality: HIGH
depends_on:
  - source_service_id: svc-04-runbook-ai
    target_service_id: svc-04-runbook-ai-agent
    dependency_type: SYNC_RPC
adrs:
  - ADR-01
  - ADR-02
  - ADR-03
  - ADR-04
requirements:
  - WAF-01
  - WAF-02
  - WAF-03
  - WAF-04
  - WAF-05
  - WAF-06
  - SAIF-PIJ
  - SAIF-EDH
  - SAIF-RAC
  - SAIF-MST
  - SAIF-DMS
  - GOV-R13
policy_source: SPANNER_LIVE
gate_1_proposal_id: GATE1-20261218-SVC-04-RUNBOOK-AI
as_of_timestamp: "2026-12-18T13:22:00+07:00"
---

# Enterprise Solution Design & Specification: Machine Performance Monitoring Assistant (`svc-04-runbook-ai`)

## Document Control

| Field | Value |
| :--- | :--- |
| **Spec ID** | `SPEC-20261218-SVC-04-RUNBOOK-AI` |
| **Workload Type** | `Hybrid` |
| **Status** | `In Review` |
| **Author** | `group-demo-04@pantana.altostrat.com` |
| **Date** | `2026-12-18` |
| **Version** | `1.0` |
| **Discovery Reference** | `N/A` |
| **Baseline Reference** | `N/A (Greenfield)` |
| **Phase 1 Gate Approval** | `GATE1-20261218-SVC-04-RUNBOOK-AI` (`APPROVED` in Cloud Spanner) |
| **Governing Policy Source** | `SPANNER_LIVE` (`WAF-01..06`, `SAIF-PIJ`, `SAIF-EDH`, `SAIF-RAC`, `SAIF-MST`, `SAIF-DMS`, `GOV-R13`) |

---

## 1. Executive Summary & Problem Framing

### 1.1 Business Context & Problem Statement
- **Context & Motivation:** Reliability and condition monitoring engineers currently inspect rotating-equipment telemetry exported to Excel workbooks (`.xlsx` containing vibration velocity, bearing temperature, discharge pressure, and RPM) and manually cross-reference standard operating procedure (SOP) runbooks to diagnose abnormal machine conditions. This manual correlation increases Mean Time to Diagnose (MTTD) and introduces human oversight risk during shift handovers.
- **Goals:**
  1. Ingest validated Excel (`.xlsx`) machine condition and runbook workbooks into CMEK-encrypted Cloud Storage and normalized Cloud SQL (PostgreSQL + `pgvector`) tables in `asia-southeast1`.
  2. Detect abnormal machine conditions using deterministic SQL threshold and statistical z-score rules (zero LLM arithmetic hallucination).
  3. Recommend grounded, step-by-step runbook actions with exact workbook/sheet/row citations (`1.000` groundedness).
  4. Support optional maintenance ticket creation strictly gated by an externalized Human-in-the-Loop (`RequestInput`) approval modal with `X-Idempotency-Key`.

### 1.2 Scope Definition & Operational / Autonomy Boundaries
- **In-Scope Automated Capabilities:**
  - IAP-authenticated Excel `.xlsx` workbook upload, MIME/size/schema validation, formula/macro stripping (`openpyxl(data_only=True)`), and DLP/Model Armor ingestion screening.
  - Deterministic SQL anomaly evaluation (`NORMAL`, `WARNING`, `CRITICAL`) against per-machine thresholds (`anomaly_thresholds`).
  - Hybrid `pgvector` + SQL runbook retrieval and SSE-streamed diagnostic synthesis.
- **Human-Gated / Role-Approved Capabilities:**
  - Creating a persisted maintenance ticket in `maintenance_tickets` requires explicit signed engineer confirmation via `POST /api/v1/tickets/approve` outside the LLM context window.
- **Explicit Non-Goals (Out-of-Scope):**
  - Direct PLC/SCADA write-back or autonomous machine shutdown/trip commands.
  - Anonymous or public internet access (`allUsers` strictly prohibited per `WAF-02`).
  - Multi-region active-active replication in `nonprod`.
- **Autonomous Agent vs. Externalized HITL Boundaries (`SAIF-RAC`):**
  - **Autonomous Read-Only Scope:** `ConditionAnalystSubagent` (read-only IAM SA + PostgreSQL `SELECT`-only role) executes machine inventory queries, SQL anomaly calculations, and grounded runbook retrieval without confirmation.
  - **Deterministic Human-in-the-Loop (HITL) Gated Scope:** `TicketActionSubagent` drafts a ticket proposal and suspends via `RequestInput`. The FastAPI backend enforces a hard cap (`<= 5` tickets/user/hour), validates `X-Idempotency-Key`, and verifies the IAP-authenticated engineer confirmation before writing.

### 1.3 Workload-Specific Acceptance Criteria & SLAs
- **Universal Operational SLAs (`WAF-03`, `WAF-05`):**
  - **Composite Availability SLO & Error Budget:** `99.9%` monthly availability (`43.2m` monthly error budget) in `prod`.
  - **API / Page Latency & Throughput:** `GET /healthz` p95 `<= 150ms`; deterministic SQL anomaly API p95 `<= 500ms` at `25 RPS`; Excel ingest (`<= 20MB`) p95 `<= 2.5s`.
  - **Recovery Objectives:** `RTO <= 15m` | `RPO <= 5m` (Cloud SQL regional HA + PITR in `prod`).
- **Agentic Quality & Streaming SLAs (`SAIF-DMS`, `GOV-R13`):**
  - **Streaming Latency:** `TTFT p95 <= 1.5s` | `End-to-End Turn p95 <= 4.0s`.
  - **Agent Evaluation Gates (`agents-cli eval`):** Tool Selection Precision `>= 95%`, Factual Groundedness `1.000` (`100%`), SAIF Adversarial Block Rate `100%`.

---

## 2. System Architecture, Topology & Code Contracts

### 2.1 Architecture Diagram
See companion interactive diagram [svc-04-runbook-ai-architecture.html](../../docs/svc-04-runbook-ai-architecture.html) and [svc-04-runbook-ai-architecture.md](../../docs/svc-04-runbook-ai-architecture.md).

```mermaid
sequenceDiagram
    actor Eng as Reliability Engineer
    participant IAP as Pattern 1B Direct Cloud Run IAP (--iap)
    participant UI as React/Vite Web UI (cloud_run)
    participant API as FastAPI Proxy & Excel Ingest (cloud_run)
    participant GCS as Cloud Storage CMEK (90d TTL)
    participant SQL as Cloud SQL Postgres + pgvector (CMEK)
    participant Guard as Model Armor + Cloud DLP (4-Point)
    participant Agent as ADK Orchestrator & Subagents (agent_runtime)

    Eng->>IAP: HTTPS + Google Workspace SSO
    IAP->>UI: Verified x-goog-iap-jwt-assertion (@caller_email)
    opt Excel Workbook Upload
        UI->>API: POST /api/v1/excel/ingest (.xlsx <= 20MB)
        API->>Guard: Scan parsed text cells (PIJ + DLP)
        API->>GCS: Archive raw .xlsx (CMEK)
        API->>SQL: Upsert telemetry_readings + runbook_steps (pgvector)
        API-->>UI: 200 OK (ingestion summary + SHA-256)
    end
    UI->>API: POST /api/v1/chat/stream (SSE + verified User Auth)
    API->>Guard: 1. before_agent / before_model (Direct PIJ + DLP Tokenize)
    Guard->>Agent: Sanitized Prompt + @caller_email
    Agent->>SQL: ConditionAnalystSubagent (SELECT-only SQL + pgvector)
    SQL-->>Agent: Anomaly rows + cited runbook chunks
    Agent->>Guard: 2. after_tool_callback (Indirect PIJ Scan)
    Guard-->>Agent: Verified Tool Payload
    opt Optional Maintenance Ticket (SAIF-RAC Externalized HITL)
        Agent-->>API: Suspend RequestInput (draft ticket payload)
        API-->>UI: Render Deterministic Ticket Confirmation Modal
        Eng->>API: POST /api/v1/tickets/approve (X-Idempotency-Key)
        API->>SQL: Enforce Rate Cap & Idempotent INSERT
    end
    Agent->>Guard: 3. after_model_callback (DLP Scrub + URL Allowlist)
    Guard-->>API: Grounded SSE Stream
    API-->>UI: Real-Time Diagnostic & Runbook Steps
```

### 2.2 Service Interaction Flow & Agent Topology
- **Service & Component Interaction Flow (`cloud_run`):**
  - `svc-04-runbook-ai` serves the React/Vite dashboard + FastAPI backend in `asia-southeast1`.
  - Middleware verifies `x-goog-iap-jwt-assertion` on every `/api/v1/*` request (`WAF-02`), extracts `@caller_email`, and enforces per-user rate limits.
  - Excel ingestion parses `.xlsx` workbooks in read-only value mode (`openpyxl(read_only=True, data_only=True)`) to neutralize macros/formulas, archives the workbook to Cloud Storage, and upserts rows into Cloud SQL PostgreSQL.
- **Agent Topology & Orchestration Flow (`agent_runtime`):**
  - **Root Orchestrator (`OrchestratorAgent`):** Pinned `gemini-2.5-flash-001`, `AGENT_MAX_STEPS=8`, `AGENT_MAX_FIX_ROUNDS=2`.
  - **Read-Only Subagent (`ConditionAnalystSubagent`):** Pinned `gemini-2.5-pro-001`, bound to read-only SA (`sa-runbook-reader`) and PostgreSQL `SELECT`-only role.
  - **Bounded Action Subagent (`TicketActionSubagent`):** Pinned `gemini-2.5-flash-001`, bound to `sa-runbook-action`, drafts maintenance tickets and pauses on externalized `RequestInput` HITL.
  - **Canonical MECE Intent Topology (LLM-routed; zero regex/keyword routing per `GOV-R13`):**
    1. `INGEST_STATUS` — Inspect ingested workbooks, machine list, and latest reading timestamps.
    2. `ANOMALY_DIAGNOSIS` — Evaluate deterministic SQL threshold/z-score breaches for a machine or unit.
    3. `RUNBOOK_RECOMMENDATION` — Retrieve cited SOP runbook steps matching diagnosed failure modes.
    4. `CREATE_MAINTENANCE_TICKET` — Draft a HITL-gated maintenance work order.
    5. `OTHERS` — Out-of-scope queries (PLC write commands, HR/finance, unrelated chitchat) declined cleanly without tool calls.

### 2.3 Compute Runtime, WAF 6-Pillar Alignment & Model Selection

| Dimension | Web Frontend, Backend APIs & Policy Gate (`cloud_run`) | Conversational AI & Reasoning Engine (`agent_runtime`) |
| :--- | :--- | :--- |
| **Target Runtime** | Google Cloud Run (`svc-04-runbook-ai`) + Cloud SQL PostgreSQL + Cloud Storage | Gemini Enterprise Agent Platform (`svc-04-runbook-ai-agent`) |
| **Compute & Sizing** | Non-root Python 3.12 + React static bundle; `1 vCPU / 1GiB`; `nonprod min-instances=0`, `prod min-instances=1`, `max-instances=10`; `asia-southeast1` | Managed ADK runtime co-located in `asia-southeast1` |
| **Model Selection** | Deterministic Application (zero LLM calls inside SQL threshold math) | Pinned `gemini-2.5-flash-001` (routing/tickets) & `gemini-2.5-pro-001` (multi-sensor diagnosis); Provisioned Throughput + PayGo spillover |
| **Deployment & Governance** | Cloud Build (`cloudbuild.yaml`, `VERIFIED` SLSA L3, `CLOUD_LOGGING_ONLY`) + Terraform Infrastructure Manager | `agents-cli deploy --deployment-target agent_runtime` with CMEK + 4-point Model Armor/DLP |

### 2.4 Data Models, API Contracts & UI State Schemas
- **Database Schema & Pydantic Contracts (`app/models/schemas.py`):**
  ```python
  from datetime import datetime
  from enum import Enum
  from pydantic import BaseModel, Field

  class AnomalySeverity(str, Enum):
      NORMAL = "NORMAL"
      WARNING = "WARNING"
      CRITICAL = "CRITICAL"

  class TelemetryReading(BaseModel):
      machine_id: str = Field(..., min_length=2, max_length=64)
      recorded_at: datetime
      vibration_mm_s: float = Field(..., ge=0.0, le=500.0)
      bearing_temp_c: float = Field(..., ge=-40.0, le=400.0)
      pressure_bar: float = Field(..., ge=0.0, le=1000.0)
      rpm: float = Field(..., ge=0.0, le=50000.0)
      source_workbook: str
      source_row: int = Field(..., ge=2)

  class AnomalyFinding(BaseModel):
      machine_id: str
      metric: str
      observed_value: float
      warning_limit: float
      critical_limit: float
      severity: AnomalySeverity
      source_citation: str

  class TicketProposal(BaseModel):
      proposal_id: str
      machine_id: str
      severity: AnomalySeverity
      anomaly_summary: str
      recommended_runbook_id: str
      requested_by: str
  ```
- **REST API Contracts (`svc-04-runbook-ai`):**
  - `GET /health` -> `200 OK` `{"status": "alive", "service": "svc-04-runbook-ai"}`
  - `GET /healthz` -> `200 OK` `{"status": "ok", "dependencies": {"cloud_sql": "ok", "agent_runtime": "ok"}}` or `503` `{"status": "UPSTREAM_UNAVAILABLE_DEGRADED", ...}`
  - `GET /` -> Serves the Google Material 3 Engineering Web UI (`app/static/index.html`) with Excel uploader, anomaly table, cleansed KPI trend chart, SSE chat, and externalized HITL modal.
  - `GET /api/v1/dashboard` -> Returns monitored machines, standard/KPI anomaly findings, cleansed KPI time-series (`RUNNING` vs `SHUTDOWN` tagged on `Speed <= 0` + `CLEANSED_OUTLIER`), and approved maintenance tickets.
  - `POST /api/v1/excel/ingest` -> Multipart `.xlsx` (`<= 20MB`, auto-detects both standard `telemetry`/`runbooks` sheets and Wide Plant KPI Matrix sheets `Report | Object | Group | Variable | Units | <dates>...` with `Speed=0 -> SHUTDOWN` data cleansing), header `x-goog-iap-jwt-assertion`, returns `200 OK` `{"workbook_sha256": "...", "workbook_format": "wide_kpi", "telemetry_rows_upserted": 22, "runbook_rows_upserted": 5, "anomalies_detected": 3, "machines": ["K1852"]}`
  - `POST /api/v1/chat/stream` -> Body `{"session_id": "...", "message": "..."}`, returns `text/event-stream` (`X-Accel-Buffering: no`) with grounded citations or `503 UPSTREAM_UNAVAILABLE_DEGRADED`.
  - `POST /api/v1/tickets/approve` -> Headers `x-goog-iap-jwt-assertion`, `X-Idempotency-Key: <uuid>`; Body `{"proposal_id": "...", "approved": true, "reviewer_note": "..."}`; returns `201 Created` or `409 Conflict` / `429 Too Many Requests`.
  - **Error Codes:** `400` (schema/file validation), `401` (missing/invalid IAP JWT), `403` (unauthorized unit/role), `404` (machine/proposal not found), `429` (rate cap exceeded), `503` (`UPSTREAM_UNAVAILABLE_DEGRADED` with `as_of_timestamp`, zero fake records).
- **ADK `FunctionTool` Contracts:**
  - `detect_machine_anomalies(machine_id: str, lookback_hours: int = 24)` — *When to use:* diagnosing abnormal machine conditions. *When NOT to use:* creating tickets or editing thresholds. Propagates `@caller_email` for plant/unit row ACLs.
  - `search_runbook_steps(failure_mode: str, machine_type: str, top_k: int = 5)` — *When to use:* recommending grounded SOP steps. *When NOT to use:* computing numeric telemetry anomalies.
  - `propose_maintenance_ticket(machine_id: str, severity: str, summary: str, runbook_id: str)` — *When to use:* only when engineer explicitly requests a ticket; ALWAYS suspends at `RequestInput` HITL gate.
- **UI/UX Behavioral State Machine:** `Idle` $\rightarrow$ `Uploading / Loading` $\rightarrow$ `Streaming` $\rightarrow$ (`Awaiting External HITL Confirmation` $\rightarrow$) `Success` | `Degraded Mode` | `Error`.

---

## 3. Security, Privacy, Compliance & SAIF Alignment

### 3.1 Input/Output Guardrails & Injection Defenses
- **Application Defenses (`WAF-02`, `SAIF-MST`):** Pattern 1B Direct Cloud Run IAP (`--iap`, `--no-allow-unauthenticated`, zero `allUsers`) + mandatory backend `x-goog-iap-jwt-assertion` cryptographic verification, Pydantic strict validation, parameterized SQLAlchemy/psycopg queries, `openpyxl(read_only=True, data_only=True)` formula stripping, CSP headers, CodeMender SAST (`cm find/verify/fix`), Artifact Analysis, SLSA L3 (`VERIFIED`), and Binary Authorization.
- **4-Point Inline Model Armor + Cloud DLP (`sdpSettings`) Callbacks (`SAIF-PIJ`, `SAIF-EDH`):**
  1. `before_agent_callback` & `before_model_callback`: Screen prompts for Direct PIJ/jailbreaks and tokenize PII/secrets before LLM, cache, session, or logs.
  2. `after_tool_callback`: Scan all SQL/RAG rows sourced from uploaded Excel files for **Indirect Prompt Injection (`SAIF-PIJ`)** before re-entering model context.
  3. `after_model_callback`: Scrub outbound PII/secrets (`SDD`) and enforce strict outbound URL allowlist (`IMO`) to prevent Markdown exfiltration.
  4. **Excel Ingest Gate:** Scan text cells at upload time so poisoned workbooks are rejected before persistence.

### 3.2 Identity Delegation, Authorization & Execution Sandboxing
- **Zero-Trust IAM:** Dedicated per-tier Service Accounts (`sa-runbook-proxy`, `sa-runbook-reader`, `sa-runbook-action`); zero default compute SAs; non-root container (`USER 10001`).
- **Anti-Confused-Deputy (`SAIF-RAC`):** Propagate verified IAP `@caller_email` (`User Auth`) alongside attested Agent Identity so Cloud SQL queries enforce plant/unit row ACLs. `ConditionAnalystSubagent` has `SELECT`-only DB privileges; `TicketActionSubagent` cannot write without an externalized human-signed approval record.

### 3.3 Network Security, Perimeter & Compliance
- Private Cloud SQL connectivity (Private IP / Cloud SQL Auth Proxy over IAM), Cloud KMS CMEK on Cloud Storage and Cloud SQL, unified `.env` + Secret Manager (zero hardcoded secrets), `asia-southeast1` data residency, and immutable Cloud Audit Logs.

### 3.4 Governance Checklist (Rules 1–13) & SAIF 15-Risk Matrix

| Rule / Framework | Applicability | Requirement Verification |
| :--- | :--- | :--- |
| **Google Cloud WAF (6 Pillars)** | Universal | Verified in [waf-saif-review_svc-04-runbook-ai.md](../../docs/waf-saif-review_svc-04-runbook-ai.md) (`WAF-01..06`). |
| **Rules 1–5 (SCM, Quality, CodeMender, SLSA L3, Cloud Build)** | Universal | PR-only `feat/*` -> `main`, `ruff`/`mypy`, `cm find/verify/fix`, `cloudbuild.yaml` (`VERIFIED` + `CLOUD_LOGGING_ONLY`). |
| **Rules 6–10 (`/healthz`, SLOs, `.env`/CMEK, Terraform, Zero-Trust IAM)** | Universal | Dual `/health` + `/healthz`, SLO burn-rate alerts, Pattern 1B Direct IAP (zero `allUsers`), Terraform Infra Manager. |
| **Rule 13 (`GOV-R13`)** | Universal | Mandatory 4-Step RCA + `ask_question` on any test/eval failure; zero fake fallback records or regex routing. |
| **Rules 11–12 (`google-adk`, SAIF 2.0, Live Evals)** | Hybrid / AI Agent | `google-adk` on `agent_runtime`, MECE intents (`OTHERS`), 4-point Model Armor/DLP, DLP-safe `agents-cli eval`. |

- **15 Official SAIF Risks:** Full 15-risk mitigation matrix (`DP`, `UTD`, `EDH`, `MST`, `MXF`, `MDT`, `DMS`, `MRE`, `IIC`, `PIJ`, `MEV`, `SDD`, `ISD`, `IMO`, `RAC`) codified in [waf-saif-review_svc-04-runbook-ai.md](../../docs/waf-saif-review_svc-04-runbook-ai.md).

---

## 4. Resiliency, Reliability & State Integrity

### 4.1 Execution Boundaries & Anti-Loop Safeguards (`SAIF-DMS`)
- HTTP/DB timeouts: Cloud SQL query `5s`, Excel upload `20s`, Agent turn `45s`.
- Per-user rate caps: `30` chat requests/min, `10` Excel uploads/hour, `5` maintenance tickets/hour; Cloud Run `max-instances=10`.
- ADK hard ceilings: `AGENT_MAX_STEPS=8`, `AGENT_MAX_FIX_ROUNDS=2`, max `8,192` input tokens / `2,048` output tokens per turn.

### 4.2 Idempotency & Transactional Consistency
- `POST /api/v1/tickets/approve` requires `X-Idempotency-Key` stored in a unique PostgreSQL constraint (`idempotency_key UNIQUE`), ensuring retries never create duplicate maintenance tickets.
- `POST /api/v1/excel/ingest` wraps batch upserts in an ACID transaction keyed by `(workbook_sha256, source_row)`.

### 4.3 High Availability, Graceful Degradation & Model Fallbacks (`WAF-03`, `GOV-R13`)
- Regional multi-zone Cloud Run + Cloud SQL regional HA with PITR in `prod` (`RTO <= 15m`, `RPO <= 5m`).
- Circuit breakers + bounded exponential backoff with jitter on Cloud SQL and Vertex AI calls. On sustained failure, return typed `503 UPSTREAM_UNAVAILABLE_DEGRADED` with `as_of_timestamp` — strictly zero fabricated sensor values.
- Vertex AI Provisioned Throughput baseline with automatic PayGo spillover in `prod`.

---

## 5. Observability, Operations & AgentOps

### 5.1 End-to-End Tracing, Health Probes & Span Hierarchy (`WAF-01`)
- `GET /health` (container liveness) and `GET /healthz` (Cloud SQL + Agent Runtime readiness) wired to Cloud Run probes and Cloud Monitoring SLO burn-rate alerts (`99.9%` availability).
- OpenTelemetry W3C `traceparent` spans exported to Cloud Trace across `IAP -> Cloud Run FastAPI -> Model Armor/DLP -> ADK Orchestrator -> Subagent -> Gemini LLM -> Cloud SQL FunctionTool -> Post-Tool PIJ Scan`.

### 5.2 Structured Logging & Correlation
- JSON structured logs to Cloud Logging correlated by `logging.googleapis.com/trace`, `spanId`, and DLP-tokenized `session_id`; zero raw PII/tokens/secrets; immutable Cloud Audit Logs.

### 5.3 CI/CD, Automated Testing & Continuous Evaluation
- `cloudbuild.yaml` runs `ruff` + `mypy` $\rightarrow$ `pytest` (Deterministic Unit Tests + `hypothesis` PBT writing JUnit XML to `artifacts/`) $\rightarrow$ DLP-safe `agents-cli eval run` (`evals/datasets/*.jsonl`, gating `>= 95%` tool precision, `1.000` groundedness, `100%` SAIF block rate) $\rightarrow$ CodeMender SAST + Artifact Analysis + SLSA L3 $\rightarrow$ canary deploy + `/healthz` smoke test with auto-rollback $\rightarrow$ Speed-1 `POST /v1/specs/sync`.

---

## 6. Performance Optimization, FinOps & Sustainability

### 6.1 Latency Engineering & Caching Strategy (`WAF-05`)
- 100% single-region co-location in `asia-southeast1` (Cloud Run, Agent Runtime, Model Armor, Cloud KMS, GCS, Cloud SQL).
- Cloud Run Startup CPU Boost, SQLAlchemy connection pooling, composite index on `(machine_id, recorded_at DESC)` + HNSW index on `runbook_steps.embedding`, TTL + single-flight cache (`60s`) on `anomaly_thresholds`, Vertex AI Context Caching on system prompts/runbooks, and SSE streaming (`X-Accel-Buffering: no`).

### 6.2 Unit-Cost Modeling, Sustainability & Token Economics (`WAF-04`, `WAF-06`)
- **Unit Economics KPI:** Target `<= $4.50 per 1,000 diagnostic turns` in `nonprod/prod` (detailed live GCP Billing BoM available via `/gcp-cost-estimator`).
- **FinOps Governance:** Mandatory labels (`env`, `service=svc-04-runbook-ai`, `owner=group-demo-04`, `cost_center=reliability-eng`), BigQuery Billing Export + Budget Alerts, `nonprod` scale-to-zero (`min-instances=0`), Flash/Pro tiered model routing, and Vertex AI Context Caching (50%–90% cached input savings).
- **Sustainability (`GreenOps`):** `asia-southeast1` selected under APAC latency/residency constraints, scale-to-zero idle compute in `nonprod`, 90-day GCS lifecycle TTL purging raw staged `.xlsx` files after verified DB ingestion, and Carbon Footprint export to BigQuery.

---

## 7. Architectural Decision Records (ADRs)

| ADR ID | Competing WAF Pillars / Constraints | Architectural Tension | Selected Resolution & Justification |
| :--- | :--- | :--- | :--- |
| **ADR-01** | **Security** vs. **Cost & Simplicity** | Global External ALB + Cloud Armor (`Pattern 1A`) vs. `$0` idle edge cost for a single-region internal tool. | Select **Pattern 1B Direct Cloud Run IAP (`--iap`)** with mandatory `x-goog-iap-jwt-assertion` verification and app-layer rate caps; preserve Pattern 1A Terraform toggle. |
| **ADR-02** | **AI Accuracy & Security (`SAIF-PIJ`)** vs. **Ingest Simplicity** | Passing raw Excel `.xlsx` directly to an LLM vs. structured DB ingestion. | Parse `.xlsx` once via `openpyxl(data_only=True)` + Model Armor/DLP into **Cloud Storage (CMEK) + Cloud SQL PostgreSQL/`pgvector`** for 100% deterministic anomaly math and grounded RAG. |
| **ADR-03** | **Decoupling & Least Privilege (`SAIF-RAC`)** vs. **Deployment Simplicity** | Monolithic container running UI + LLM tools vs. Dual-Runtime separation. | Split `cloud_run` (`svc-04-runbook-ai`) from `agent_runtime` (`svc-04-runbook-ai-agent`) with separate read-only vs. bounded action SAs. |
| **ADR-04** | **Reliability (`WAF-03`)** vs. **Engineering Integrity (`GOV-R13`)** | Masking upstream outages with fake sensor data vs. failing cleanly. | Return typed `503 UPSTREAM_UNAVAILABLE_DEGRADED` + `as_of_timestamp` on sustained dependency failure; zero synthetic mock records. |

### ADR-01: Pattern 1B Direct Cloud Run IAP for Internal Workforce Edge
- **Context & Options Considered:** Pattern 1A (Global ALB + Cloud Armor + IAP, `~$20+/mo` idle LB cost) vs. Pattern 1B (Direct Cloud Run `--iap`, `$0` idle baseline).
- **Decision & Consequences:** Adopt Pattern 1B for single-region internal engineers in `asia-southeast1` with strict backend JWT signature/audience verification and per-user rate limiting. If external/B2B or multi-region failover is added later, flip Terraform variable `enable_pattern_1a_alb = true`.

### ADR-02: Structured Excel Ingestion to Cloud Storage (CMEK) + Cloud SQL PostgreSQL (`pgvector`)
- **Context & Options Considered:** On-the-fly LLM spreadsheet reading vs. deterministic ETL into Cloud SQL PostgreSQL + `pgvector`.
- **Decision & Consequences:** Adopt structured ETL using `openpyxl(read_only=True, data_only=True)` with Model Armor/DLP screening on ingest. Eliminates numeric hallucination (`MEV`), neutralizes Excel macro/formula PIJ (`SAIF-PIJ`), and enables sub-500ms SQL anomaly checks.

---

## 8. Failure Mode & Effects Analysis (FMEA)

| ID | Component / Flow | Failure Mode | Blast Radius & User Impact | Detection Signal (SLO / Alert / Probe) | Automated Mitigation & WAF Graceful Degradation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **FMEA-01** | Cloud SQL PostgreSQL | Connection pool exhaustion or zonal fault | Anomaly queries and Excel ingest fail | `/healthz` readiness failure + 5xx SLO burn-rate alert | Trip circuit breaker after bounded retries (exponential backoff + jitter); return `503 UPSTREAM_UNAVAILABLE_DEGRADED` (zero fake sensor data); automatic regional HA failover in `prod`. |
| **FMEA-02** | Pattern 1B IAP Auth Edge | Missing/forged/expired `x-goog-iap-jwt-assertion` | Unauthorized access attempt | Cloud Logging 401/403 spike alert | Reject immediately with `401/403`; enforce per-user rate cap and `max-instances=10`. |
| **FMEA-03** | Excel `.xlsx` Ingest | Malformed workbook, macro payload, or Indirect PIJ in cell | Poisoned telemetry or prompt hijack | Ingest validator `400` / Model Armor block metric | Reject workbook before DB write, quarantine audit log entry, return structured validation errors. |
| **FMEA-04** | ADK Agent / RAG Retrieval | Indirect Prompt Injection (`SAIF-PIJ`) in retrieved runbook text | Attempted rogue tool call or data exfiltration | `after_tool_callback` Model Armor block event | Quarantine chunk before LLM re-entry, abort turn safely, emit sanitized security telemetry. |
| **FMEA-05** | Vertex AI / Ticket HITL | 429 quota burst, reasoning loop, or duplicate ticket retry | Delayed diagnosis or duplicate work order | `AGENT_MAX_STEPS` guard, Vertex 429 metric, DB unique key | Spillover to PayGo, enforce `AGENT_MAX_STEPS=8`, require externalized HITL + `X-Idempotency-Key` deduplication. |

---

## 9. Step-by-Step Implementation Plan & Test Design

> [!IMPORTANT]
> Every step defines both **Deterministic Unit Tests (`pytest`)** and **Generative Property-Based Tests (`hypothesis`)** before writing production code. Any failure triggers the mandatory **4-Step RCA Protocol (`GOV-R13`)** with `ask_question` sign-off.

### Step 1: Core Data Models, Excel Parser & Deterministic Anomaly Engine
- **Implementation:** Author `app/models/schemas.py`, `app/services/excel_ingestor.py` (`openpyxl(read_only=True, data_only=True)` + schema/size checks), and `app/services/anomaly_detector.py` (deterministic threshold & z-score classification).
- **Unit Tests (`tests/unit/test_anomaly_and_excel.py`):** Boundary tests for `NORMAL`/`WARNING`/`CRITICAL` thresholds, malformed `.xlsx` rejection, formula stripping, and empty-sheet handling.
- **Property-Based Tests (`tests/pbt/test_anomaly_invariants.py`):** `hypothesis` invariants verifying monotonic severity (`observed >= critical_limit => CRITICAL`), non-negative telemetry bounds, and Pydantic JSON round-trip lossless serialization.
- **Completion Criteria:** 100% unit and PBT pass rate (`artifacts/junit-unit.xml`, `artifacts/junit-pbt.xml`).

### Step 2: ADK Agent Architecture, 4-Point SAIF 2.0 Callbacks & Tool Registry (`agent_runtime`)
- **Implementation:** Author `agent/orchestrator.py` (`google-adk` `OrchestratorAgent`, `ConditionAnalystSubagent`, `TicketActionSubagent`), MECE intent routing (`OTHERS`), pinned models, `AGENT_MAX_STEPS=8`, 4-point Model Armor/Cloud DLP callbacks (`agent/guardrails.py`), and read-only / HITL-gated `FunctionTool`s.
- **Unit Tests (`tests/unit/test_agent_guardrails.py`):** Direct/Indirect PIJ callback interception, DLP PII tokenization, `OTHERS` rejection, and HITL suspension before ticket writes.
- **Property-Based Tests (`tests/pbt/test_saif_invariants.py`):** `hypothesis` tests verifying zero raw PII/email leakage after DLP callback across fuzzed strings, canonical intent enum membership, and 100% rejection of unapproved ticket mutations (`SAIF-RAC`).
- **DLP-Safe Live Agent Evaluation (`evals/datasets/runbook_eval.jsonl`):** `agents-cli eval run` against synthetic machine datasets (`>= 95%` tool precision, `1.000` groundedness, `100%` SAIF adversarial block rate).

### Step 3: FastAPI Backend, IAP JWT Verification, SSE Proxy & Health Probes (`cloud_run`)
- **Implementation:** Author `app/main.py` with `GET /health`, `GET /healthz`, `POST /api/v1/excel/ingest`, `POST /api/v1/chat/stream` (SSE), `POST /api/v1/tickets/approve` (`X-Idempotency-Key` + rate cap), IAP JWT verifier, and circuit breaker returning `503 UPSTREAM_UNAVAILABLE_DEGRADED`.
- **Unit Tests (`tests/unit/test_api_endpoints.py`):** Valid/invalid IAP JWT (`401/403`), Excel upload (`200`/`400`), SSE streaming, idempotent ticket approval (`201`/`409`/`429`), and `/healthz` degraded `503`.
- **Property-Based Tests (`tests/pbt/test_api_invariants.py`):** Idempotency deduplication invariant across repeated `X-Idempotency-Key` sequences, monotonic rate limiter, and zero stack-trace leakage on fuzzed bad inputs.
- **Completion Criteria:** 100% passing API unit and PBT suites.

### Step 4: React/Vite Engineering Dashboard & HITL Confirmation UI
- **Implementation:** Author `frontend/` with Excel drag-and-drop uploader, machine anomaly status table, SSE chat panel with grounded runbook citations, explicit degraded-mode banner, and externalized HITL maintenance ticket confirmation modal.
- **Unit Tests (`frontend/src/__tests__/`):** Component rendering, safe Markdown escaping, degraded banner, and HITL modal confirmation flow.
- **Property-Based Tests (`frontend/src/__tests__/state.pbt.test.ts`):** `fast-check` state reducer invariants across randomized UI event sequences (never entering `TicketSubmitted` without `HitlConfirmed`).
- **Completion Criteria:** 100% passing frontend unit and PBT suites.

### Step 5: Security Gates, CodeMender SAST & WAF/SAIF Compliance Audit
- **Implementation:** Run `ruff`, `mypy`, `validate_waf_saif.py`, and CodeMender SAST (`cm find`, `cm verify`, `cm fix`) saving audit reports to `docs/codemender-*.md`.
- **Unit & Property-Based Tests:** Security regression tests and `hypothesis` URL allowlist / cell sanitization invariants.
- **Completion Criteria:** Zero High/Critical SAST findings and zero WAF/SAIF violations.

### Step 6: Terraform IaC, Cloud Build CI/CD (SLSA L3) & Live Smoke Verification
- **Implementation:** Author `terraform/` (Cloud Run Pattern 1B `--iap`, Cloud SQL PostgreSQL + `pgvector` CMEK, GCS 90-day TTL CMEK, Secret Manager, SLO alerts), `.env.example`, and finalize `cloudbuild.yaml`.
- **Unit & Property-Based Tests:** `terraform validate`, `.env` loader isolation PBT (`NONPROD_*` vs `PROD_*`), and post-deploy `/healthz` smoke test.
- **Completion Criteria:** `validate_sdlc_gate.py --phase operation --strict` passes cleanly.

---

## 10. Plan Progress Tracking & Living Spec Synchronization
- **Progress Report:** Tracked in [PROGRESS_REPORT_20261218.md](../plan/PROGRESS_REPORT_20261218.md) and indexed in [specs/README.md](../README.md).
- **Living Spec Sync:** Any schema, API, ADR, or FMEA change during implementation updates this SDD in the same commit (**Zero Spec Drift**) and syncs to Cloud Spanner via `propose_adr_or_spec_sync` (Speed 2) and post-merge CI `POST /v1/specs/sync` (Speed 1).
- **RCA Log (`GOV-R13`):** All test/eval failure root-cause analyses and stakeholder `ask_question` decisions are logged in [PROGRESS_REPORT_20261218.md](../plan/PROGRESS_REPORT_20261218.md).
