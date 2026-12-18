---
spec_id: PLAN-20261218-SVC-04-RUNBOOK-AI
repo: KASIDOY/runbook-ai
spec_kind: PLAN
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

# Living Progress Report — `svc-04-runbook-ai` (`2026-12-18`)

## Milestone Status

| Phase / Step | Status | Evidence / Proposal ID |
| :--- | :--- | :--- |
| **Phase 0: Repo & Workspace Init** | Completed | Branch `feat/phase1-inception`, `specs/`, `docs/`, `cloudbuild.yaml`, `.gitignore`, `.gcloudignore` |
| **Phase 1: Inception & Gate 1** | Approved | `GATE1-20261218-SVC-04-RUNBOOK-AI` (`APPROVED` in Cloud Spanner, `tamper_detected: false`) |
| **Phase 2 (Steps 2.1–2.3): SDD & Gate 2A** | Approved | `GATE2A-20261218-SVC-04-RUNBOOK-AI` (`APPROVED` in Cloud Spanner, 10/10 WAF/SAIF checks) |
| **Step 1: Data Models, Excel Parser & Anomaly Engine** | Completed | `app/models/schemas.py`, `app/services/excel_ingestor.py`, `app/services/anomaly_detector.py` |
| **Step 2: ADK Agent & 4-Point SAIF Guardrails** | Completed | `agent/guardrails.py`, `agent/orchestrator.py`, `evals/run_evals.py` (`precision=1.0`, `groundedness=1.0`, `saif_block_rate=1.0`) |
| **Step 3: FastAPI Backend, IAP & `/healthz`** | Completed | `app/main.py`, `app/services/repository.py`, `tests/unit/test_runbook_ai.py`, `tests/pbt/test_invariants_pbt.py` |
| **Step 4–6: Google-Style Web UI, Wide KPI Cleansing, Container & IaC** | Completed | `app/static/index.html` (Google Material 3), `app/services/wide_kpi_parser.py` (`Speed=0 -> SHUTDOWN` cleansing), `Dockerfile`, `terraform/main.tf`, `agents-cli-manifest.yaml`, `docs/codemender-20261218-svc-04-runbook-ai.md`, 9/9 pytest + 5/5 evals |

## Rule 13 (`GOV-R13`) RCA Log
- **RCA-01 (`2026-12-18`):** `test_excel_parser_rejects_formulas_and_indirect_pij` failed because `openpyxl.load_workbook(..., data_only=True)` returned `None` for uncached Excel formulas (`=CMD|...`), bypassing the explicit `SAIF-PIJ` formula prefix check and raising a downstream Pydantic `ValidationError`.
  - **Stakeholder Decision (`ask_question`):** Selected **Option A** — single-pass `data_only=False` strict static-values mode in `app/services/excel_ingestor.py` (rejecting all active `=`, `+`, `@` formulas and mapping `ValidationError` to `ExcelValidationError` / HTTP `400`).
