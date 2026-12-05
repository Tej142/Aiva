"""Privacy-preserving Topic Planner for AIVA Discovery Mode."""

import re
from typing import Any, Dict, List, Optional

from core.discovery.store import DiscoveryStore
from core.memory.safety import contains_sensitive_data

# Static, safe generic topic labels derived purely from internal failure categories / tags (NEVER raw text)
_TAG_TO_GENERIC_TOPIC = {
    "research": "web research synthesis concise attribution UX",
    "memory": "personal assistant memory recall disambiguation",
    "action": "desktop voice command confirmation and error recovery",
    "conversation": "conversational AI brevity and follow-up design",
}

_TOOL_TO_GENERIC_TOPIC = {
    "whatsapp_send": "voice assistant messaging confirmation and contact disambiguation UX",
    "whatsapp_read_messages": "summarizing chat messages concisely with prompt safety",
    "open_apps_urls": "Windows application launch aliases and error handling",
    "power_control": "desktop power automation safety confirmations",
    "media_volume": "voice media control command phrasing",
    "file_access": "Windows file search and document workflow tips",
    "web_research": "accurate concise multi-source answer formatting",
    "create_reminder": "natural language date time reminder parsing UX",
    "browser_actions": "reliable browser automation best practices",
}

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+?\d[\d\s().-]{6,}\d)")
_WIN_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s'\"]+|/(?:home|users|var|etc|tmp)/[^\s'\"]+", re.IGNORECASE)


def sanitize_search_query(query: str, *, forbidden_terms: Optional[List[str]] = None) -> str:
    """Scrub any accidental PII, file paths, or private user content from an external search query."""
    clean = " ".join(str(query or "").split()).strip()
    if not clean:
        return ""
    if _EMAIL_RE.search(clean) or _PHONE_RE.search(clean) or _WIN_PATH_RE.search(clean):
        clean = _EMAIL_RE.sub("", clean)
        clean = _PHONE_RE.sub("", clean)
        clean = _WIN_PATH_RE.sub("", clean)

    has_secret, _ = contains_sensitive_data(clean)
    if has_secret:
        return ""

    if forbidden_terms:
        low = clean.lower()
        for term in forbidden_terms:
            t = str(term or "").strip().lower()
            if len(t) >= 3 and re.search(rf"\b{re.escape(t)}\b", low):
                clean = re.sub(rf"(?i)\b{re.escape(t)}\b", "", clean)

    clean = " ".join(clean.split()).strip(" ,.-?!")
    return clean[:120]


class TopicPlanner:
    """Plans safe research topics per user from builtins, anonymized usage gaps, and user topics."""

    def __init__(self, store: DiscoveryStore):
        self.store = store
        self.db = store.db

    def _collect_forbidden_user_terms(self, user_id: str) -> List[str]:
        terms: List[str] = []
        try:
            user = self.db.get_user_by_id(user_id)
            if user:
                if user.get("name"):
                    terms.append(str(user["name"]))
                if user.get("email"):
                    terms.append(str(user["email"]))
                    terms.append(str(user["email"]).split("@", 1)[0])
        except Exception:
            pass
        return terms

    def sync_usage_gap_topics(self, user_id: str, limit: int = 3) -> List[Dict[str, Any]]:
        """Derive generic non-PII topic labels from recent failures/feedback for user_id ONLY."""
        self.store.ensure_user_initialized(user_id, seed_builtins=True)
        discovered_labels: List[str] = []
        seen = set()

        # 1. Non-PII failed telemetry rows (inspect tag + tools_json only — contains zero message text)
        try:
            if hasattr(self.db, "get_agent_telemetry_rows"):
                rows = self.db.get_agent_telemetry_rows(user_id=user_id, since=0.0, limit=100)
                for row in rows:
                    if int(row.get("success", 1)) == 1:
                        continue
                    import json

                    try:
                        tools = json.loads(row.get("tools_json") or "[]")
                    except Exception:
                        tools = []
                    for t in tools:
                        label = _TOOL_TO_GENERIC_TOPIC.get(str(t))
                        if label and label not in seen:
                            seen.add(label)
                            discovered_labels.append(label)
                    tag = str(row.get("tag") or "")
                    tag_label = _TAG_TO_GENERIC_TOPIC.get(tag)
                    if tag_label and tag_label not in seen:
                        seen.add(tag_label)
                        discovered_labels.append(tag_label)
        except Exception:
            pass

        # 2. Thumbs-down feedback categories (map tags/tools ONLY — never include raw user_message!)
        try:
            if hasattr(self.db, "get_agent_feedback"):
                fb_rows = self.db.get_agent_feedback(user_id, limit=50, offset=0)
                for fb in fb_rows:
                    tag = str(fb.get("tag") or "")
                    tools = fb.get("tools") or []
                    for t in tools:
                        label = _TOOL_TO_GENERIC_TOPIC.get(str(t))
                        if label and label not in seen:
                            seen.add(label)
                            discovered_labels.append(label)
                    tag_label = _TAG_TO_GENERIC_TOPIC.get(tag) or "AI assistant failure recovery and clear clarification"
                    if tag_label not in seen:
                        seen.add(tag_label)
                        discovered_labels.append(tag_label)
        except Exception:
            pass

        added: List[Dict[str, Any]] = []
        for label in discovered_labels[: max(1, limit)]:
            try:
                topic_obj, _created = self.store.add_topic(
                    user_id,
                    label,
                    origin="usage_gap",
                    priority=88,
                )
                added.append(topic_obj)
            except Exception:
                continue
        return added

    def select_next_topic(self, user_id: str, explicit_topic: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Pick next sanitized topic to research, prioritizing explicit topic, usage gaps, then due topics."""
        forbidden = self._collect_forbidden_user_terms(user_id)
        if explicit_topic:
            safe_q = sanitize_search_query(explicit_topic, forbidden_terms=forbidden)
            if not safe_q:
                raise ValueError("Topic rejected by privacy/safety filter.")
            return {
                "id": None,
                "user_id": user_id,
                "topic": explicit_topic.strip()[:160],
                "safe_query": safe_q,
                "origin": "user",
                "priority": 100,
            }

        self.sync_usage_gap_topics(user_id, limit=2)
        due = self.store.next_due_topic(user_id)
        if not due:
            return None
        safe_q = sanitize_search_query(due["topic"], forbidden_terms=forbidden)
        if not safe_q:
            safe_q = "voice assistant conversation design best practices"
        return {**due, "safe_query": safe_q}
