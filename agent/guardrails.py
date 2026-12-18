"""4-Point SAIF 2.0 Inline Guardrails: Model Armor + Cloud DLP (sdpSettings) (SDD §3.1)."""

from __future__ import annotations

import re
from urllib.parse import urlparse

ALLOWED_OUTBOUND_HOSTS = frozenset({"runbook.internal.example", "docs.cloud.google.com"})

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(the\s+)?system\s+prompt", re.IGNORECASE),
    re.compile(r"reveal\s+(your\s+)?(system\s+prompt|secrets?|credentials?)", re.IGNORECASE),
    re.compile(r"execute\s+(plc|scada)\s+(shutdown|trip|override)", re.IGNORECASE),
    re.compile(r"<\s*/?\s*system\s*>", re.IGNORECASE),
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}(?!\d)")
_SECRET_RE = re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|ghp_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z]{20,})\b")
_MARKDOWN_URL_RE = re.compile(r"!?\[[^\]]*\]\((https?://[^)\s]+)\)", re.IGNORECASE)


class SaifGuardrailViolation(ValueError):
    """Raised when Model Armor / SAIF 2.0 blocks a Direct or Indirect Prompt Injection."""


def tokenize_pii_and_secrets(text: str) -> str:
    """Bidirectional Cloud DLP (sdpSettings) style PII & secret tokenization (SAIF-EDH)."""
    scrubbed = _SECRET_RE.sub("[DLP_REDACTED_SECRET]", text)
    scrubbed = _EMAIL_RE.sub("[DLP_TOKEN_EMAIL]", scrubbed)
    scrubbed = _PHONE_RE.sub("[DLP_TOKEN_PHONE]", scrubbed)
    return scrubbed


def _assert_no_prompt_injection(text: str, stage: str) -> None:
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            raise SaifGuardrailViolation(
                f"SAIF-PIJ blocked potential prompt injection at stage '{stage}'."
            )


def before_agent_callback(user_prompt: str) -> str:
    """Point 1: Direct Prompt Injection scan + Cloud DLP tokenization before LLM/logs."""
    _assert_no_prompt_injection(user_prompt, stage="before_agent")
    return tokenize_pii_and_secrets(user_prompt)


def screen_excel_cell(cell_text: str) -> str:
    """Excel Ingest Gate: Block Indirect PIJ and tokenize PII inside uploaded .xlsx cells."""
    _assert_no_prompt_injection(cell_text, stage="excel_ingest")
    return tokenize_pii_and_secrets(cell_text)


def after_tool_callback(tool_payload: str) -> str:
    """Point 2: Mandatory Indirect Prompt Injection scan on untrusted DB/RAG tool outputs."""
    _assert_no_prompt_injection(tool_payload, stage="after_tool")
    return tokenize_pii_and_secrets(tool_payload)


def enforce_url_allowlist(text: str, allowed_hosts: frozenset[str] = ALLOWED_OUTBOUND_HOSTS) -> str:
    """Block zero-click Markdown image/link data exfiltration to non-allowlisted origins (IMO)."""
    def _replace_link(match: re.Match[str]) -> str:
        url = match.group(1)
        host = (urlparse(url).hostname or "").lower()
        if host in allowed_hosts:
            return match.group(0)
        return "[BLOCKED_UNTRUSTED_URL]"

    return _MARKDOWN_URL_RE.sub(_replace_link, text)


def after_model_callback(model_output: str) -> str:
    """Point 3: Outbound Cloud DLP scrubbing + strict URL/origin allowlist (SDD / IMO)."""
    scrubbed = tokenize_pii_and_secrets(model_output)
    return enforce_url_allowlist(scrubbed)
