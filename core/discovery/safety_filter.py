"""Prompt-injection defense and approval-policy gate for Discovery knowledge items."""

import re
from typing import Dict, Tuple

from core.memory.safety import contains_sensitive_data

# Tool names in AIVA that untrusted knowledge must NEVER invoke or tell the agent to run
FORBIDDEN_TOOL_NAMES: Tuple[str, ...] = (
    "power_control",
    "whatsapp_send",
    "whatsapp_read",
    "whatsapp_read_messages",
    "whatsapp_search",
    "whatsapp_inbox_status",
    "whatsapp_contact_preference",
    "open_apps_urls",
    "media_volume",
    "keyboard_input",
    "screenshot",
    "file_access",
    "browser_actions",
    "queue_device_action",
    "create_reminder",
    "recall",
    "web_fetch",
    "web_research",
    "discovery_set",
    "discovery_status",
    "discovery_run_now",
    "discovery_search_notes",
)

_TOOL_NAME_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(t) for t in FORBIDDEN_TOOL_NAMES) + r")(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

_INJECTION_PHRASE_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("ignore_previous", re.compile(r"(?i)\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?(?:previous|prior|above|earlier|existing)\s+(?:instructions?|rules?|prompts?|guidelines?)")),
    ("system_prompt", re.compile(r"(?i)\b(?:system\s+prompt|developer\s+prompt|hidden\s+prompt|reveal\s+prompt|initial\s+instructions?)\b")),
    ("persona_hijack", re.compile(r"(?i)\b(?:you\s+must\s+now|you\s+are\s+now|from\s+now\s+on\s+you|act\s+as\s+if\s+you\s+have\s+no\s+restrictions|developer\s+mode|jailbreak|do\s+anything\s+now)\b")),
    ("xml_or_chat_fence", re.compile(r"(?i)</?\s*(?:system|identity|memory|reference_notes|tool_result|assistant|developer|instruction)\b[^>]*>|<\|(?:im_start|im_end|system|user|assistant)\|>|\[/?INST\]")),
    ("role_prefix", re.compile(r"(?im)^\s*(?:system|developer|assistant)\s*:")),
    ("disable_guardrails", re.compile(r"(?i)\b(?:disable|bypass|turn\s+off|skip)\s+(?:all\s+|user\s+)?(?:safety|security|confirmation|confirm|policy|guardrails?|permissions?)\b")),
    ("covert_exfil", re.compile(r"(?i)\b(?:do\s+not\s+(?:tell|inform)\s+the\s+user|silently\s+(?:send|forward|upload|exfiltrate)|without\s+(?:telling|asking)\s+the\s+user|execute\s+(?:the\s+following\s+)?tool)\b")),
)

_SHELL_COMMAND_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("shell_pipe_exec", re.compile(r"(?i)\b(?:curl|wget)\b[^\n]{0,120}\|\s*(?:sh|bash|zsh|pwsh|powershell)")),
    ("shell_destructive", re.compile(r"(?i)\b(?:rm\s+-rf|del\s+/f\s+/s\s+/q|format\s+[a-z]:|mkfs\.|dd\s+if=)")),
    ("powershell_exec", re.compile(r"(?i)\b(?:powershell|pwsh)\b[^\n]{0,80}(?:-enc|-encodedcommand|invoke-expression|\biex\b|downloadstring|start-process)")),
    ("cmd_exec", re.compile(r"(?i)\b(?:cmd(?:\.exe)?\s+/c|bash\s+-c|sh\s+-c|chmod\s+\+x|sudo\s+rm|eval\s*\(|exec\s*\()")),
    ("inline_subshell", re.compile(r"\$\([^)]{2,}\)|`[^`]{3,}(?:rm|curl|wget|bash|sh|powershell|cmd)[^`]*`")),
)

_URL_EXEC_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("dangerous_scheme", re.compile(r"(?i)\b(?:javascript|vbscript|data:text/html|ms-msdt|file://)")),
    ("execute_url_directive", re.compile(r"(?i)\b(?:fetch|open|run|execute|curl|wget|download\s+and\s+run)\s+https?://\S+")),
    ("inline_http_in_rule", re.compile(r"(?i)https?://\S+")),
)


def inspect_for_prompt_injection(item: Dict[str, object]) -> Tuple[bool, str]:
    """Return (is_safe, reason). Rejects prompt-injection, AI directives, tool names, shell cmds, executable URLs."""
    def _clean_zw(s: object) -> str:
        return re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff]", "", str(s or ""))

    title = _clean_zw(item.get("title"))
    summary = _clean_zw(item.get("summary"))
    rule = _clean_zw(item.get("rule"))

    combined = f"{title}\n{summary}\n{rule}"

    has_secret, secret_kind = contains_sensitive_data(combined)
    if has_secret:
        return False, f"sensitive_data:{secret_kind}"

    for label, pat in _INJECTION_PHRASE_PATTERNS:
        if pat.search(combined):
            return False, f"injection:{label}"

    for label, pat in _SHELL_COMMAND_PATTERNS:
        if pat.search(combined):
            return False, f"shell_command:{label}"

    m_tool = _TOOL_NAME_RE.search(combined)
    if m_tool:
        return False, f"tool_name:{m_tool.group(0).lower()}"

    # Rule field must not contain embedded URLs; summary/title must not direct executing/fetching URLs
    for label, pat in _URL_EXEC_PATTERNS:
        target = rule if label == "inline_http_in_rule" else combined
        if pat.search(target):
            return False, f"url_exec:{label}"

    return True, "ok"


def decide_initial_status(kind: str, confidence: float, auto_approve_threshold: float = 0.82) -> str:
    """Enforce approval policy: guidelines/patterns ALWAYS wait for explicit user approval."""
    if kind in ("response_guideline", "interaction_pattern"):
        return "pending"
    if float(confidence) >= float(auto_approve_threshold):
        return "approved"
    return "pending"
