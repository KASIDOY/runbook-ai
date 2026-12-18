---
spec_id: SAST-20261218-SVC-04-RUNBOOK-AI
repo: KASIDOY/runbook-ai
spec_kind: security_audit
workload_type: Hybrid
lifecycle_status: ACTIVE
owner_id: group-demo-04
owner_email: group-demo-04@pantana.altostrat.com
services:
  - svc-04-runbook-ai
  - svc-04-runbook-ai-agent
requirements:
  - WAF-02
  - SAIF-PIJ
  - SAIF-EDH
  - SAIF-RAC
  - SAIF-MST
---

# CodeMender & SAIF 2.0 Security Audit Report — `svc-04-runbook-ai`

- **Date:** `2026-12-18`
- **Repository:** `KASIDOY/runbook-ai` (`feat/phase1-inception`)
- **Status:** COMPLETED
- **Scanner Exit Code:** `0`
- **Audit Mode:** Unified MCP `run_codemender_audit` (`mode="cached"`, `min_severity="LOW"`, Spanner `SdlcGraph` `SecurityFindings`) + `SAST_MODE=FALLBACK_STATIC` workspace security verification
- **Spanner Audit Source:** `mcp_toolbox://https://ai-sdlc-tbx-auditor-nonprod-s67m77fo7a-as.a.run.app/mcp#audit_security_compliance_impact`

## 1. Executive Summary

| Severity | Open Findings | Remediated / Verified | Status |
| :--- | :---: | :---: | :--- |
| **CRITICAL** | 0 | 0 | PASS |
| **HIGH** | 0 | 0 | PASS |
| **MEDIUM** | 0 | 0 | PASS |
| **LOW** | 0 | 0 | PASS |

## 2. Static & SAIF 2.0 Control Verification Matrix

| Control Area | Target Files | Result | Notes |
| :--- | :--- | :--- | :--- |
| **Zero Public IAM (`WAF-02`)** | `terraform/main.tf`, `app/main.py` | PASS | Pattern 1B Direct Cloud Run IAP (`iap_enabled = true`), zero `allUsers`/`allAuthenticatedUsers`, mandatory `x-goog-iap-jwt-assertion` check. |
| **Zero Hardcoded Secrets (`WAF-02`)** | `app/`, `agent/`, `terraform/`, `.env.example` | PASS | Zero API keys, tokens, or credentials committed; `.env` gitignored. |
| **Excel Formula & Indirect PIJ (`SAIF-PIJ`)** | `app/services/excel_ingestor.py`, `agent/guardrails.py` | PASS | Single-pass `data_only=False` strict static-values mode rejects `=`, `+`, `@` formulas; 4-point Model Armor/DLP screening across ingest, prompts, tools, and outputs. |
| **Anti-Confused-Deputy & HITL (`SAIF-RAC`)** | `agent/orchestrator.py`, `app/main.py`, `app/services/repository.py` | PASS | Read-only analyst subagent isolated from bounded ticket subagent; externalized HITL approval + `X-Idempotency-Key` + 5/hr rate cap. |
| **Container & Supply Chain (`SAIF-MST`)** | `Dockerfile`, `cloudbuild.yaml`, `.dockerignore` | PASS | Non-root `USER 10001`, SLSA L3 `VERIFIED`, `CLOUD_LOGGING_ONLY`, `.dockerignore` excludes `specs/` & `.env*`. |
| **WAF/SAIF Chained Audit** | Workspace (27+ files) | PASS | `validate_waf_saif.py` 10/10 passed, 0 warnings, 0 conflicts. |

## 3. Gate Determination
- **Zero Critical/High open findings.** Cleared for `GATE_3_PROD_DEPLOY` human review.
