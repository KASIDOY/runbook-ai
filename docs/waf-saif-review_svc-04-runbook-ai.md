---
spec_id: WAF-SAIF-20261218-SVC-04-RUNBOOK-AI
repo: KASIDOY/runbook-ai
spec_kind: architecture_review
workload_type: Hybrid
lifecycle_status: PROPOSED
owner_id: group-demo-04
owner_email: group-demo-04@pantana.altostrat.com
services:
  - svc-04-runbook-ai
  - svc-04-runbook-ai-agent
apis:
  - service_id: svc-04-runbook-ai
    method: GET
    path: /health
  - service_id: svc-04-runbook-ai
    method: GET
    path: /healthz
  - service_id: svc-04-runbook-ai
    method: POST
    path: /api/v1/excel/ingest
  - service_id: svc-04-runbook-ai
    method: POST
    path: /api/v1/chat/stream
  - service_id: svc-04-runbook-ai
    method: POST
    path: /api/v1/tickets/approve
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
as_of_timestamp: "2026-12-18T13:15:00+07:00"
---

# Google Cloud WAF & SAIF 2.0 Architecture Review — `svc-04-runbook-ai`

> **Supreme Precedence Compliance:** Assessed against the live Cloud Spanner `SdlcGraph` Governing Policy Store (`mcp_toolbox://https://ai-sdlc-tbx-analyst-nonprod-s67m77fo7a-as.a.run.app/mcp#query_governing_policies`, 12 active policies retrieved `2026-12-18`). Google Cloud Well-Architected Framework (WAF) and Google Secure AI Framework (SAIF / SAIF 2.0) take strict precedence.

## 1. Executive Framing & Workload Profile

| Attribute | Decision |
| :--- | :--- |
| **Service Name** | `svc-04-runbook-ai` (Cloud Run UI/API Proxy) + `svc-04-runbook-ai-agent` (Gemini Enterprise Agent Runtime) |
| **GCP Project & Region** | `ai-sdlc-demo-517710` / `asia-southeast1` (single-region co-location per `WAF-05`) |
| **Scope & Lifecycle** | True Greenfield (`KASIDOY/runbook-ai`, branch `feat/phase1-inception`) |
| **Workload Type** | `Hybrid` Dual-Runtime (`cloud_run` + `agent_runtime`) |
| **Target Personas** | Internal Reliability & Condition Monitoring Engineers (authenticated via Google Workspace / IAP) |
| **Core Problem** | Engineers manually inspect Excel machine condition workbooks (vibration, bearing temperature, pressure, RPM) and search scattered SOPs to diagnose anomalies and execute runbooks. |
| **Data Source** | Excel Files (`.xlsx`) uploaded to CMEK-encrypted **Cloud Storage**, parsed and validated into **Cloud SQL for PostgreSQL + `pgvector`** (`machines`, `telemetry_readings`, `anomaly_thresholds`, `runbook_steps`, `maintenance_tickets`). |
| **Action Boundary** | **Read-Only** anomaly detection & runbook recommendation by default + **Optional HITL-Gated** maintenance ticket creation (`SAIF-RAC`). |
| **Non-Goals (Phase 1)** | Direct PLC/SCADA write-back or autonomous machine shutdown commands; anonymous public access; multi-region active-active failover in nonprod. |

---

## 2. Canonical ADK Agent Hierarchy & MECE Intent Topology (`agent_runtime`)

1. **`OrchestratorAgent` (Pinned `gemini-2.5-flash-001` router):** Classifies incoming engineer requests into a MECE intent taxonomy with strict `AGENT_MAX_STEPS=8` and token ceilings (`SAIF-DMS`):
   - `INGEST_STATUS`: Query ingested Excel workbook status, machine inventory, and latest timestamps.
   - `ANOMALY_DIAGNOSIS`: Run deterministic SQL/statistical threshold checks on `telemetry_readings` vs `anomaly_thresholds` (zero hallucinated arithmetic).
   - `RUNBOOK_RECOMMENDATION`: Retrieve grounded SOP steps via `pgvector` hybrid search on `runbook_steps` with exact source workbook/sheet/row citations (`1.000` groundedness).
   - `CREATE_MAINTENANCE_TICKET`: Draft a structured maintenance ticket payload and pause at an **externalized `RequestInput` HITL gate** before committing any write (`SAIF-RAC`).
   - `OTHERS`: Out-of-scope requests (HR, finance, general chitchat, or PLC write commands) rejected politely without tool execution.
2. **Risk-Partitioned Subagents (`SAIF-RAC`):**
   - **`ConditionAnalystSubagent` (Strictly Read-Only SA):** Holds `roles/cloudsql.client` + PostgreSQL `SELECT`-only role on `machines`, `telemetry_readings`, `anomaly_thresholds`, and `runbook_steps`. Uses pinned `gemini-2.5-pro-001` for multi-sensor root-cause synthesis.
   - **`TicketActionSubagent` (Bounded Action SA):** Narrow schema-validated `create_maintenance_ticket` tool with `X-Idempotency-Key`, rate cap (max 5 tickets/user/hour), and mandatory cryptographically verified externalized HITL approval outside LLM `Session.state`.

---

## 3. Google Cloud Well-Architected Framework (6 Pillars) Review

| Policy ID | Pillar | Target & Architectural Controls for `svc-04-runbook-ai` | Status |
| :--- | :--- | :--- | :--- |
| **`WAF-01`** | **Operational Excellence** | 100% Terraform Infrastructure Manager IaC (`svc-04-runbook-ai-nonprod`/`prod`), Cloud Build canary revision rollouts (`requestedVerifyOption: VERIFIED`, `logging: CLOUD_LOGGING_ONLY`), dual `GET /health` (liveness) & `GET /healthz` (Cloud SQL + Agent Runtime dependency probe), OpenTelemetry traces to Cloud Trace, and multi-window SLO burn-rate alerts in Cloud Monitoring. | Compliant |
| **`WAF-02`** | **Security, Privacy & Compliance** | Zero `allUsers`/`allAuthenticatedUsers`. **Pattern 1B: Direct Cloud Run IAP (`--iap`)** with `--no-allow-unauthenticated` + mandatory backend `x-goog-iap-jwt-assertion` signature & audience verification. Least-privilege dedicated SAs (`sa-runbook-proxy`, `sa-runbook-reader`, `sa-runbook-action`). Cloud KMS CMEK on GCS Excel bucket and Cloud SQL; Secret Manager for DB credentials; CodeMender SAST + Artifact Analysis + SLSA L3 + Binary Authorization (`SAIF-MST`). | Compliant |
| **`WAF-03`** | **Reliability & Graceful Degradation** | Pragmatic SLOs: **99.9%** monthly availability (`prod`), **RTO <= 15 min**, **RPO <= 5 min** (Cloud SQL regional HA + PITR in `prod`). Circuit breakers, bounded timeouts (DB `5s`, Agent `45s`), exponential backoff + jitter, Vertex AI Provisioned Throughput + PayGo spillover. On upstream outage, return typed `503 UPSTREAM_UNAVAILABLE_DEGRADED` or verified cached read-only runbook stamped `is_cached_degraded: true` + `as_of_timestamp` — zero synthetic fake records (`GOV-R13`). | Compliant |
| **`WAF-04`** | **Cost Optimization (FinOps)** | Mandatory cost labels (`env`, `service=svc-04-runbook-ai`, `owner=group-demo-04`, `cost_center=reliability-eng`). Non-prod Cloud Run scale-to-zero (`min-instances=0`) & Cloud SQL zonal instance; Vertex AI Context Caching for repeated runbook corpora; tiered model routing (`gemini-2.5-flash-001` for routing/extraction, `gemini-2.5-pro-001` for complex multi-sensor diagnosis). Unit economics KPI: `$ / 1,000 diagnostic turns`. | Compliant |
| **`WAF-05`** | **Performance Optimization** | Full single-region co-location in `asia-southeast1` (Cloud Run, Agent Runtime, Model Armor, Cloud KMS, GCS, Cloud SQL). Target p95 API latency `<= 500ms` (SQL anomaly lookup), TTFT `<= 1.5s` via SSE streaming (`X-Accel-Buffering: no`), Startup CPU Boost enabled, `min-instances=1` in `prod`, and TTL + single-flight caching on threshold lookups. | Compliant |
| **`WAF-06`** | **Sustainability (GreenOps)** | Co-located in `asia-southeast1` (satisfying low-RTT APAC residency first per WAF Sustainability trade-off rule), tiered model routing to minimize Watts-per-token, scale-to-zero in `nonprod`, 90-day GCS lifecycle TTL to purge raw staged Excel uploads after verified DB ingestion, and Carbon Footprint export to BigQuery. | Compliant |

---

## 4. Google SAIF & SAIF 2.0 Security Blueprint (6 Elements & 15 Risks)

### 4.1 4-Point Inline AI Guardrails & Excel Ingestion Hygiene
Because Excel `.xlsx` files are untrusted user-supplied documents, every cell and sheet is treated as a potential **Indirect Prompt Injection (`SAIF-PIJ`)** and **PII/Secret leakage (`SAIF-EDH`)** vector:
1. **Excel Ingest Gate (`POST /api/v1/excel/ingest`):** Strict `.xlsx` MIME/magic-byte check, max 20 MB, formula/macro stripping (`openpyxl` `data_only=True`), schema validation, and **Model Armor + Cloud DLP (`sdpSettings`)** scan before writing rows to Cloud SQL.
2. **Point 1 (`before_agent_callback` / `before_model_callback`):** Model Armor screens engineer prompts for direct PIJ/jailbreaks; Cloud DLP tokenizes any employee PII/credentials before LLM submission, caching, or logging (`SAIF-PIJ`, `SAIF-EDH`).
3. **Point 2 (`after_tool_callback`):** Model Armor scans all SQL/RAG runbook chunks retrieved from Excel-sourced tables for **Indirect Prompt Injection (`SAIF-PIJ`)** before they enter the reasoning context.
4. **Point 3 (`after_model_callback`):** Cloud DLP scrubs output + strict URL/origin allowlist blocks zero-click Markdown exfiltration (`![leak](https://...)`).
5. **Point 4 (DLP-Safe Live Evals):** `agents-cli eval` executes strictly against synthetic/de-identified machine datasets in `nonprod`.

### 4.2 Complete 15 Official SAIF Risks Mapping

| Layer | SAIF Risk | Control in `svc-04-runbook-ai` |
| :--- | :--- | :--- |
| **Data** | `DP` (Data Poisoning) | Authenticated IAP uploads only, strict Excel schema/bounds validation, immutable ingestion audit log (`uploader_email`, SHA-256). |
| **Data** | `UTD` (Unauthorized Training Data) | Zero customer data used for foundation model training (Vertex AI enterprise data governance guarantee). |
| **Data** | `EDH` (Excessive Data Handling) | Cloud DLP `sdpSettings` bidirectional tokenization bound to Model Armor; 90-day GCS staging TTL (`SAIF-EDH`). |
| **Infra** | `MST` (Model Source Tampering) | Vertex AI managed pinned foundation models (`gemini-2.5-flash-001`, `gemini-2.5-pro-001`) + KMS P-256 signed skills (`SAIF-MST`). |
| **Infra** | `MXF` (Model Exfiltration) | Private Vertex AI endpoints; no raw weight hosting; least-privilege IAM. |
| **Infra** | `MDT` (Model Deployment Tampering) | Cloud Build SLSA L3 (`VERIFIED`) + Artifact Analysis + Binary Authorization + SHA-256 pinned container digests (`SAIF-MST`). |
| **Infra** | `DMS` (Denial of ML Service) | Hard `AGENT_MAX_STEPS=8`, `AGENT_MAX_FIX_ROUNDS=2`, 45s timeout, per-user rate caps, Provisioned Throughput + PayGo spillover (`SAIF-DMS`). |
| **Model** | `MRE` (Model Reverse Engineering) | Internal IAP-authenticated workforce only; no logit/probability exposure. |
| **Model** | `IIC` (Insecure Integrated Component) | CodeMender SAST (`cm find/verify/fix`), `openpyxl` safe read-only mode (no macros/external XML entities), Dependency CVE scan. |
| **Model** | `PIJ` (Prompt Injection — Direct & Indirect) | 4-point Model Armor callbacks (`before_agent`, `before_model`, `after_tool`, `after_model`) + Excel cell sanitization (`SAIF-PIJ`). |
| **Model** | `MEV` (Model Evasion) | Deterministic SQL/statistical anomaly checks in PostgreSQL — LLM never computes numeric pass/fail thresholds alone. |
| **Model** | `SDD` (Sensitive Data Disclosure) | `after_model_callback` Cloud DLP output scrubbing + URL/origin allowlist. |
| **Model** | `ISD` (Inferred Sensitive Data) | End-user identity (`User Auth` / IAP `@caller_email`) propagated to enforce plant/unit-level row ACLs. |
| **App** | `IMO` (Insecure Model Output) | Strict Pydantic JSON response schemas + React safe Markdown rendering (zero raw HTML injection). |
| **App** | `RAC` (Rogue Actions) | Read-only analyst subagent separated from bounded ticket subagent; externalized `RequestInput` HITL gate + `X-Idempotency-Key` (`SAIF-RAC`). |

---

## 5. Key Architecture Decision Records (Phase 1 ADRs)

- **ADR-01 (Pattern 1B Direct Cloud Run IAP vs. Pattern 1A ALB + Cloud Armor):** Selected **Pattern 1B (`--iap`)** for `svc-04-runbook-ai` because it is a single-region (`asia-southeast1`) internal workforce tool with `$0` idle baseline cost optimization (`WAF-04`). Compensating controls: mandatory backend `x-goog-iap-jwt-assertion` cryptographic verification, `--no-allow-unauthenticated`, and application-level per-user rate limiting. Upgrade path to Pattern 1A (Global ALB + Cloud Armor) is preserved via Terraform module toggle if external/multi-region access is required later.
- **ADR-02 (Excel `.xlsx` Staging in GCS + Cloud SQL PostgreSQL/`pgvector`):** Rather than letting an LLM parse raw `.xlsx` files on every prompt (slow, error-prone, `SAIF-PIJ` risk), Excel files are validated once on ingest into CMEK-encrypted Cloud Storage and loaded into normalized PostgreSQL tables + `pgvector` runbook embeddings so anomaly math is 100% deterministic and runbook answers are 100% grounded.
- **ADR-03 (Dual-Runtime Split `cloud_run` + `agent_runtime`):** Separates stateless Web UI / Excel upload / SSE streaming proxy (`cloud_run`) from stateful ADK cognitive orchestration (`agent_runtime`) per WAF Principle 3 (Decouple) and `SAIF-RAC`.
- **ADR-04 (Rule 13 & WAF Graceful Degradation — `GOV-R13`):** Any test/eval failure triggers the mandatory 4-Step RCA protocol; transient Cloud SQL or Vertex AI outages return typed `503 UPSTREAM_UNAVAILABLE_DEGRADED` without synthetic mock sensor data.
