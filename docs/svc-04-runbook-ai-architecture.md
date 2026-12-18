---
spec_id: ARCH-20261218-SVC-04-RUNBOOK-AI
repo: KASIDOY/runbook-ai
spec_kind: architecture_diagram
workload_type: Hybrid
lifecycle_status: PROPOSED
owner_id: group-demo-04
owner_email: group-demo-04@pantana.altostrat.com
services:
  - svc-04-runbook-ai
  - svc-04-runbook-ai-agent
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
---

# System Architecture — Machine Performance Monitoring Assistant (`svc-04-runbook-ai`)

- **Interactive Standalone Diagram:** [svc-04-runbook-ai-architecture.html](./svc-04-runbook-ai-architecture.html)
- **WAF & SAIF 2.0 Architecture Review:** [waf-saif-review_svc-04-runbook-ai.md](./waf-saif-review_svc-04-runbook-ai.md)
- **Target Deployment:** GCP Project `ai-sdlc-demo-517710` | Region `asia-southeast1` | Mode: True Greenfield Dual-Runtime (`Hybrid`)

## 1. End-to-End Dual-Runtime Topology

```mermaid
flowchart LR
    Eng([Reliability Engineer]) -->|HTTPS + Google Workspace SSO| IAP["Pattern 1B: Direct Cloud Run IAP (--iap)<br/>Zero allUsers | x-goog-iap-jwt-assertion"]

    subgraph CloudRun["Cloud Run Boundary (cloud_run | asia-southeast1)"]
        UI["React/Vite Web UI<br/>Excel Upload + Anomaly Dashboard + Chat"]
        API["FastAPI Proxy & Excel Ingest API<br/>/health | /healthz | /api/v1/excel/ingest<br/>/api/v1/chat/stream (SSE) | /api/v1/tickets/approve"]
        UI --> API
    end

    IAP --> UI
    IAP --> API

    subgraph AgentRuntime["Gemini Enterprise Agent Platform (agent_runtime | asia-southeast1)"]
        InGuard["Point 1: Model Armor + Cloud DLP<br/>(before_agent / before_model)"]
        Orch["ADK OrchestratorAgent<br/>(gemini-2.5-flash-001 | MAX_STEPS=8)"]
        ReadSub["ConditionAnalystSubagent<br/>(Read-Only SA | gemini-2.5-pro-001)"]
        ToolGuard["Point 2: Model Armor Indirect PIJ Scan<br/>(after_tool_callback)"]
        ActSub["TicketActionSubagent<br/>(Bounded Action SA + X-Idempotency-Key)"]
        HITL["Externalized RequestInput HITL Gate<br/>(Signed Engineer Approval)"]
        OutGuard["Point 3: Model Armor + DLP Scrub<br/>+ URL Allowlist (after_model)"]

        InGuard --> Orch
        Orch --> ReadSub
        ReadSub --> ToolGuard --> Orch
        Orch --> ActSub --> HITL
        Orch --> OutGuard
    end

    subgraph DataPlane["Data & Security Plane (asia-southeast1 | Cloud KMS CMEK)"]
        GCS["Cloud Storage (CMEK)<br/>Staged Excel (.xlsx) | 90-day TTL"]
        SQL["Cloud SQL PostgreSQL + pgvector<br/>telemetry_readings | anomaly_thresholds<br/>runbook_steps | maintenance_tickets"]
        Secrets["Secret Manager + Cloud KMS (CMEK)"]
        Obs["Cloud Monitoring + Cloud Trace (OTel)<br/>+ Cloud Logging + BigQuery Carbon"]
    end

    API -->|Validated .xlsx + DLP Scan| GCS
    API -->|Normalized Rows + Embeddings| SQL
    API -->|Verified User Auth + SSE| InGuard
    OutGuard -->|Grounded SSE Stream| API
    ReadSub -->|SELECT-only SQL & pgvector| SQL
    HITL -->|Idempotent Ticket Write| SQL
    Eng -.->|Signed UI Confirmation| HITL
```

## 2. Core Data & Control Flows

1. **Excel Ingestion Flow (`POST /api/v1/excel/ingest`):**
   - Engineer uploads machine condition / runbook `.xlsx` workbook via IAP-authenticated UI.
   - FastAPI validates MIME/size, parses cell values with `openpyxl(data_only=True, read_only=True)` (stripping formulas/macros), scans text cells through **Model Armor + Cloud DLP** (`SAIF-PIJ`, `SAIF-EDH`), archives the raw file in **CMEK-encrypted Cloud Storage** (90-day lifecycle TTL per `WAF-06`), and upserts normalized telemetry + `pgvector` runbook embeddings into **Cloud SQL PostgreSQL**.
2. **Anomaly Detection & Runbook Recommendation Flow (`POST /api/v1/chat/stream`):**
   - Cloud Run verifies `x-goog-iap-jwt-assertion` (`WAF-02`) and forwards the authenticated `@caller_email` context to `agent_runtime`.
   - `OrchestratorAgent` routes `ANOMALY_DIAGNOSIS` and `RUNBOOK_RECOMMENDATION` to the strictly read-only `ConditionAnalystSubagent`, which runs deterministic SQL threshold checks (vibration, temperature, pressure, z-score/limit breach) and `pgvector` runbook retrieval.
   - All retrieved rows/chunks pass `after_tool_callback` Model Armor screening before synthesis, and final output passes `after_model_callback` DLP scrubbing + URL allowlisting before SSE streaming back to the UI.
3. **Optional HITL-Gated Maintenance Ticket Flow (`POST /api/v1/tickets/approve`):**
   - `TicketActionSubagent` drafts a structured ticket (`machine_id`, `anomaly_summary`, `recommended_runbook_id`, `severity`) and suspends execution via externalized `RequestInput` HITL (`SAIF-RAC`).
   - Only after the authenticated engineer explicitly confirms in the trusted UI does the deterministic backend persist the ticket with `X-Idempotency-Key`.
4. **CI/CD & Supply Chain (`WAF-01`, `SAIF-MST`):**
   - PR-only workflow on `feat/*` $\rightarrow$ `main` via `cloudbuild.yaml` (`requestedVerifyOption: VERIFIED`, `logging: CLOUD_LOGGING_ONLY`), CodeMender SAST, Unit + Hypothesis PBT + DLP-safe live evals, Artifact Analysis, Binary Authorization, Terraform Infrastructure Manager deployment, `/healthz` smoke test with automatic rollback, and Speed-1 Spanner spec sync (`POST /v1/specs/sync`).
