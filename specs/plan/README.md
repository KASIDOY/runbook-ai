# Living Plan Progress Tracking (`specs/plan/`)

This directory houses continuous execution reports, milestone tracking documents, test verification metrics, and architectural decision records generated during implementation.

## Progress Tracking Protocol

Under the **[`ai-sdlc` master skill](../../_agents/skills/ai_sdlc/SKILL.md)** and the **Spec-Driven Development (SDD)** standard ([`_agents/rules/core_sdlc_and_safety_constitution.md`](../../_agents/rules/core_sdlc_and_safety_constitution.md)):

1. **Mandatory Progress Updates:** Whenever development pauses, a session concludes, or a major milestone is reached, developers and autonomous agents **MUST** author or update an execution progress report in this directory.
2. **Required Report Elements:**
   - **Specification Linkage:** Reference the parent feature SDD (e.g., `specs/features/SPEC-YYYYMMDD-TITLE.md`).
   - **Step-by-Step Progress Matrix:** Table detailing completed vs pending steps, implemented source files, unit test suites, property-based test suites, DLP-safe live evaluation passes, and WAF/SAIF audit status (`validate_waf_saif.py`).
   - **Verification & Quality Metrics:** Test pass rates, DLP-safe live evaluation benchmark scores ($\ge 95\%$ tool selection precision, 1.000 groundedness, 100% SAIF adversarial block rate), and latency/SLO figures.
   - **Architectural & Design Decisions:** Non-obvious design choices, WAF Cross-Pillar ADR trade-offs, and user alignments made during development.
   - **Root Cause Analysis (RCA) Log:** If any defects, red tests, or eval regressions were investigated, summarize the 4-step RCA findings and user-selected fixes ([`_agents/rules/core_sdlc_and_safety_constitution.md`](../../_agents/rules/core_sdlc_and_safety_constitution.md) Rule 13).
   - **Resumption Guide & Next Actions:** Explicit next steps for resuming development seamlessly.

## Document Naming Convention & Frontmatter
- `PROGRESS_REPORT_<YYYYMMDD>.md` (e.g. `PROGRESS_REPORT_20261207.md`)
- Include standardized YAML frontmatter (`spec_id`, `repo`, `spec_kind: PROGRESS`, `workload_type`, `lifecycle_status: ACTIVE`, `owner_id`, `services`, `apis`, `requirements`) at the top of every progress report for Cloud Spanner `SdlcGraph` ingestion.
