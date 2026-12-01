"""Model routing and LLM-driven UNDERSTAND classifier for AIVA's JARVIS loop.

`SmartModelRouter` replaces keyword/regex intent dispatch with one fast LLM call returning
strict JSON (`intent`, `entities`, `complexity`, `needs_memory`, `needs_web`, `tools_needed`,
`risk_tier`, `ambiguity`). `TieredRouter` remains exported solely for backward compatibility
with legacy unit tests.
"""

from dataclasses import dataclass, field
from datetime import datetime
import json
import re
import time
from typing import Any, Dict, List, Optional

from core.agent.telemetry import log_agent

# Legacy constant retained for backward-compatible unit tests
TIER0_MAX_RULES = 15

_VALID_COMPLEXITY = frozenset({"simple", "medium", "hard"})
_VALID_AMBIGUITY = frozenset({"none", "low", "high"})


@dataclass
class UnderstandDecision:
    """Structured output of Step 2 (UNDERSTAND)."""

    intent: str = "general_query"
    entities: List[str] = field(default_factory=list)
    complexity: str = "simple"  # simple | medium | hard
    needs_memory: bool = False
    needs_web: bool = False
    tools_needed: List[str] = field(default_factory=list)
    risk_tier: int = 0
    ambiguity: str = "none"  # none | low | high
    escalate: bool = False
    reason: str = ""
    route_ms: float = 0.0
    source: str = "llm"

    @property
    def tier(self) -> int:
        return 2 if (self.complexity == "hard" or self.escalate) else 1


def parse_understand_json(raw_text: str) -> UnderstandDecision:
    """Parse strict JSON returned by the UNDERSTAND model, tolerating fenced JSON blocks."""
    txt = (raw_text or "").strip()
    if "```" in txt:
        m_fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", txt, re.IGNORECASE)
        if m_fence:
            txt = m_fence.group(1).strip()
    if not txt.startswith("{"):
        m_obj = re.search(r"\{[\s\S]*\}", txt)
        if m_obj:
            txt = m_obj.group(0)

    obj = json.loads(txt)
    if not isinstance(obj, dict):
        raise ValueError("UNDERSTAND output must be a JSON object")

    complexity = str(obj.get("complexity") or "simple").strip().lower()
    if complexity not in _VALID_COMPLEXITY:
        complexity = "medium"

    ambiguity = str(obj.get("ambiguity") or "none").strip().lower()
    if ambiguity not in _VALID_AMBIGUITY:
        ambiguity = "low"

    try:
        risk_tier = max(0, min(3, int(obj.get("risk_tier", 0))))
    except (TypeError, ValueError):
        risk_tier = 0

    entities_raw = obj.get("entities") or []
    entities = [str(e).strip() for e in entities_raw if str(e).strip()] if isinstance(entities_raw, list) else []

    tools_raw = obj.get("tools_needed") or []
    tools_needed = [str(t).strip() for t in tools_raw if str(t).strip()] if isinstance(tools_raw, list) else []

    return UnderstandDecision(
        intent=str(obj.get("intent") or "general_query").strip()[:120] or "general_query",
        entities=entities[:10],
        complexity=complexity,
        needs_memory=bool(obj.get("needs_memory", False)),
        needs_web=bool(obj.get("needs_web", False)),
        tools_needed=tools_needed[:8],
        risk_tier=risk_tier,
        ambiguity=ambiguity,
        escalate=bool(obj.get("escalate", False) or complexity == "hard"),
        reason=str(obj.get("reason") or "").strip()[:160],
        source="llm",
    )


class SmartModelRouter:
    """Dynamic LLM-driven router replacing keyword/regex intent classification."""

    _SYSTEM_PROMPT = (
        "You are AIVA's fast UNDERSTAND classifier.\n"
        "Analyze the user message against the available tools and output ONLY valid JSON matching:\n"
        "{\n"
        '  "intent": "short snake_case intent",\n'
        '  "entities": ["people, apps, devices, topics mentioned"],\n'
        '  "complexity": "simple" | "medium" | "hard",\n'
        '  "needs_memory": true | false,\n'
        '  "needs_web": true | false,\n'
        '  "tools_needed": ["exact tool names from catalog, or []"],\n'
        '  "risk_tier": 0 | 1 | 2 | 3,\n'
        '  "ambiguity": "none" | "low" | "high",\n'
        '  "escalate": false\n'
        "}\n"
        "Rules:\n"
        "- No regex rules: interpret natural phrasing dynamically against the tool catalog.\n"
        "- needs_memory=true for personal info, saved contacts/aliases ('dad', 'mom', 'my'), reminders, preferences, or 'forget/remember'.\n"
        "- needs_memory=false for trivial math/general facts like 'what is 2+2' or 'capital of France'.\n"
        "- needs_web=true ONLY for time-sensitive info (news, weather, prices, scores), unknown entities, or explicit web search.\n"
        "- complexity='simple' for direct conversation or single tool calls; 'medium' for multi-tool sequences; 'hard' for deep synthesis or complex debugging.\n"
        "- risk_tier: 0 read-only, 1 reversible local (open app/volume/play media), 2 outward/hard-to-undo (send WhatsApp, delete file, lock/restart), 3 destructive/sensitive (shutdown/wipe/credentials)."
    )

    async def understand(
        self,
        user_input: str,
        *,
        llm_gateway: Any,
        tool_descriptions: List[Dict[str, Any]],
        context_summary: Optional[Dict[str, Any]] = None,
        timeout_s: Optional[float] = None,
    ) -> UnderstandDecision:
        t0 = time.perf_counter()
        ctx_line = json.dumps(context_summary or {}, ensure_ascii=False)
        catalog_line = json.dumps(tool_descriptions or [], ensure_ascii=False)
        messages = [
            {"role": "system", "content": self._SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Context: {ctx_line}\n"
                    f"Tools: {catalog_line}\n"
                    f"Input: {user_input}"
                ),
            },
        ]
        try:
            resp = await llm_gateway.understand(messages, timeout_s=timeout_s)
            dec = parse_understand_json(getattr(resp, "text", "") or "")
            # Clamp tools_needed to actually registered tool names
            known_tools = {str(t.get("name")) for t in (tool_descriptions or []) if t.get("name")}
            if known_tools:
                dec.tools_needed = [t for t in dec.tools_needed if t in known_tools]
            dec.route_ms = round((time.perf_counter() - t0) * 1000, 2)
            log_agent(
                "understand",
                dec.route_ms,
                "ok",
                tier=dec.tier,
                complexity=dec.complexity,
                needs_memory=dec.needs_memory,
                needs_web=dec.needs_web,
            )
            return dec
        except Exception as err:
            dur = round((time.perf_counter() - t0) * 1000, 2)
            log_agent("understand", dur, "fallback", err=type(err).__name__)
            return UnderstandDecision(
                intent="general_query",
                entities=[],
                complexity="medium",
                needs_memory=True,
                needs_web=False,
                tools_needed=[],
                risk_tier=0,
                ambiguity="low",
                escalate=False,
                reason=f"understand_fallback:{type(err).__name__}",
                route_ms=dur,
                source="fallback",
            )


_COMPOUND_RE = re.compile(r"\b(?:and\s+then|and|then|after\s+that|also)\b", re.IGNORECASE)
_TIME_DATE_RE = re.compile(
    r"^(?:what(?:'s|\s+is)\s+(?:the\s+)?(?:current\s+)?time|what\s+time\s+is\s+it|what(?:'s|\s+is)\s+today'?s?\s+date)\??$",
    re.IGNORECASE,
)
_OPEN_APP_RE = re.compile(
    r"^(?:please\s+)?(?:open|launch|start)\s+([a-zA-Z0-9 ._-]{2,28})$",
    re.IGNORECASE,
)
_VOL_SET_RE = re.compile(
    r"^(?:please\s+)?(?:set\s+)?(?:the\s+)?volume\s+(?:to\s+)?(\d{1,3})%?$",
    re.IGNORECASE,
)
_VOL_MUTE_RE = re.compile(
    r"^(?:mute|unmute)(?:\s+(?:the\s+)?(?:volume|audio|sound|pc))?$",
    re.IGNORECASE,
)
_VOL_STEP_RE = re.compile(
    r"^(?:turn\s+)?(volume\s+up|volume\s+down|increase\s+volume|decrease\s+volume|louder|quieter)$",
    re.IGNORECASE,
)
_MEDIA_PLAY_PAUSE_RE = re.compile(
    r"^(?:(play|pause|resume)(?:\s+(?:music|media|video))?|stop\s+(?:music|media)|(next|previous)\s+(?:track|song))$",
    re.IGNORECASE,
)
_LOCK_RE = re.compile(
    r"^(?:please\s+)?lock(?:\s+(?:my|the))?\s+(?:screen|pc|computer|laptop|workstation)$",
    re.IGNORECASE,
)
_SCREENSHOT_RE = re.compile(
    r"^(?:please\s+)?(?:take\s+(?:a\s+)?screenshot|screenshot|capture\s+screen)$",
    re.IGNORECASE,
)
_QUICK_SEARCH_URL_RE = re.compile(
    r"^(?:search\s+(?:on\s+)?(youtube|google)\s+(?:for\s+)?|open\s+(youtube|google|github)\s+for\s+)(.+)$",
    re.IGNORECASE,
)

# Direct Tier 2 triggers: explicit deep research and browser workflows only
_TIER2_RESEARCH_RE = re.compile(
    r"\b(?:deep\s+research|deep\s+dive|in-depth\s+research|comprehensive\s+research)\b",
    re.IGNORECASE,
)
_TIER2_BROWSER_RE = re.compile(
    r"\b(?:fill\s+(?:the\s+|out\s+)?form|book\s+a\s+(?:flight|ticket|hotel|table)|sign\s+in\s+on\s+website|log\s+into\s+website|browser\s+automation|scrape)\b",
    re.IGNORECASE,
)

_URL_ALIASES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
}


@dataclass
class RouteDecision:
    tier: int  # 0 = deterministic, 1 = fast Groq, 2 = deeper Gemini/stronger
    rule_name: str = ""
    direct_response: Optional[str] = None
    tool_name: Optional[str] = None
    tool_args: Optional[Dict[str, Any]] = None
    tag_hint: str = "conversation"
    route_ms: float = 0.0


class TieredRouter:
    """Fast <10ms router separating deterministic single-step rules from Tier 1/2 LLM reasoning."""

    RULE_COUNT = 9

    def route(self, user_input: str) -> RouteDecision:
        t0 = time.perf_counter()
        raw = (user_input or "").strip()
        low = raw.lower().rstrip(".!?")

        def _finish(dec: RouteDecision) -> RouteDecision:
            dec.route_ms = round((time.perf_counter() - t0) * 1000, 2)
            log_agent("route", dec.route_ms, "ok", tier=dec.tier, rule=dec.rule_name or "llm")
            return dec

        if not raw:
            return _finish(RouteDecision(tier=1, rule_name="empty"))

        has_compound = bool(_COMPOUND_RE.search(raw))

        if not has_compound:
            # Rule 1: Time / Date check
            if _TIME_DATE_RE.match(low):
                now = datetime.now()
                if "date" in low:
                    ans = f"Today is {now.strftime('%A, %B %d, %Y')}."
                else:
                    ans = f"It's {now.strftime('%I:%M %p').lstrip('0')}."
                return _finish(RouteDecision(tier=0, rule_name="time_date", direct_response=ans, tag_hint="conversation"))

            # Rule 2: Lock screen
            if _LOCK_RE.match(low):
                return _finish(RouteDecision(
                    tier=0, rule_name="lock_screen", tool_name="power_control", tool_args={"action": "lock"}, tag_hint="action"
                ))

            # Rule 3: Screenshot
            if _SCREENSHOT_RE.match(low):
                return _finish(RouteDecision(
                    tier=0, rule_name="screenshot", tool_name="screenshot", tool_args={"mode": "capture"}, tag_hint="action"
                ))

            # Rule 4: Mute
            if _VOL_MUTE_RE.match(low):
                return _finish(RouteDecision(
                    tier=0, rule_name="volume_mute", tool_name="media_volume", tool_args={"kind": "volume", "mute": True}, tag_hint="action"
                ))

            # Rule 5: Set volume N
            m_vol = _VOL_SET_RE.match(low)
            if m_vol:
                lvl = max(0, min(100, int(m_vol.group(1))))
                return _finish(RouteDecision(
                    tier=0, rule_name="volume_set", tool_name="media_volume", tool_args={"kind": "volume", "level": lvl}, tag_hint="action"
                ))

            # Rule 6: Volume up/down
            m_step = _VOL_STEP_RE.match(low)
            if m_step:
                txt = m_step.group(1).lower()
                delta = -10 if ("down" in txt or "decrease" in txt or "quieter" in txt) else 10
                return _finish(RouteDecision(
                    tier=0, rule_name="volume_step", tool_name="media_volume", tool_args={"kind": "volume", "delta": delta}, tag_hint="action"
                ))

            # Rule 7: Media play/pause/next/prev
            m_media = _MEDIA_PLAY_PAUSE_RE.match(low)
            if m_media:
                if "stop" in low:
                    act = "stop"
                elif m_media.group(2):
                    act = m_media.group(2).lower()
                else:
                    act = "play_pause"
                return _finish(RouteDecision(
                    tier=0, rule_name="media_control", tool_name="media_volume", tool_args={"kind": "media", "media_action": act}, tag_hint="action"
                ))

            # Rule 8: Single site search URL
            m_q = _QUICK_SEARCH_URL_RE.match(low)
            if m_q:
                from urllib.parse import quote_plus
                site = (m_q.group(1) or m_q.group(2) or "google").lower()
                q_str = quote_plus(m_q.group(3).strip())
                url = (
                    f"https://www.youtube.com/results?search_query={q_str}"
                    if site == "youtube"
                    else f"https://www.google.com/search?q={q_str}"
                )
                return _finish(RouteDecision(
                    tier=0, rule_name="quick_url_search", tool_name="open_apps_urls", tool_args={"url": url}, tag_hint="action"
                ))

            # Rule 9: Open single desktop app or named URL site (avoid swallowing web research phrases)
            m_open = _OPEN_APP_RE.match(low)
            if m_open:
                target = m_open.group(1).strip()
                words = set(target.split())
                vague_or_non_app = {"that", "this", "it", "one", "something", "them", "file", "folder", "document"}
                if not (words & vague_or_non_app) and not any(
                    bad in target for bad in ("browser for", "settings", "whatsapp chat")
                ):
                    if target in _URL_ALIASES:
                        return _finish(RouteDecision(
                            tier=0, rule_name="open_known_site", tool_name="open_apps_urls", tool_args={"url": _URL_ALIASES[target]}, tag_hint="action"
                        ))
                    return _finish(RouteDecision(
                        tier=0, rule_name="open_app", tool_name="open_apps_urls", tool_args={"app_name": target}, tag_hint="action"
                    ))

        # Direct Tier 2 ONLY for explicit deep research and browser workflows.
        # Stop escalating to Tier 2 purely because of clause count or keywords;
        # Tier 1 models escalate dynamically using the escalate tool.
        if _TIER2_RESEARCH_RE.search(raw) or _TIER2_BROWSER_RE.search(raw):
            return _finish(RouteDecision(tier=2, rule_name="tier2_complex_or_research", tag_hint="research" if _TIER2_RESEARCH_RE.search(raw) else "action"))

        # Default: Tier 1 fast Groq LLM with tools
        return _finish(RouteDecision(tier=1, rule_name="tier1_fast_agent", tag_hint="conversation"))
