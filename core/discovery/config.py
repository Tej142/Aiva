"""Configuration helpers for AIVA Discovery Mode, sourced strictly from environment / .env."""

from dataclasses import dataclass, field
import os
from typing import Dict, List, Optional, Tuple


def _env_str(name: str, default: str = "") -> str:
    """Read config value from os.environ first, falling back to live .env via whatsapp_config."""
    if name in os.environ:
        return str(os.environ.get(name, default)).strip()
    try:
        from services.whatsapp_config import get_env_value

        return str(get_env_value(name, default)).strip()
    except Exception:
        return default


def _env_int(name: str, default: int, *, minimum: int = 0, maximum: int = 10_000_000) -> int:
    raw = _env_str(name, str(default))
    try:
        return max(minimum, min(maximum, int(raw)))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float, *, minimum: float = 0.0, maximum: float = 10_000.0) -> float:
    raw = _env_str(name, str(default))
    try:
        return max(minimum, min(maximum, float(raw)))
    except (TypeError, ValueError):
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env_str(name, "1" if default else "0").lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return default


def _env_csv(name: str, default: Tuple[str, ...] = ()) -> Tuple[str, ...]:
    raw = _env_str(name, "")
    if not raw:
        return default
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return tuple(parts)


DEFAULT_RSS_FEEDS: Tuple[str, ...] = (
    "https://blog.python.org/feeds/posts/default?alt=rss",
    "https://devblogs.microsoft.com/dotnet/feed/",
)


@dataclass
class DiscoveryConfig:
    """Runtime settings for Discovery Mode resolved dynamically from .env."""

    enabled_default: bool = False
    searxng_url: str = ""
    daily_max_searches: int = 100
    daily_max_pages: int = 200
    daily_max_llm_calls: int = 150
    max_storage_mb: int = 100
    idle_seconds: float = 120.0
    tick_seconds: float = 30.0
    fetch_timeout_s: float = 10.0
    fetch_max_bytes: int = 2 * 1024 * 1024
    domain_rate_limit_s: float = 1.0
    user_agent: str = "AIVA-DiscoveryBot/1.0 (+https://aivaserve.duckdns.org; personal-assistant-research)"
    domain_blocklist: Tuple[str, ...] = field(default_factory=tuple)
    rss_feeds: Tuple[str, ...] = field(default_factory=lambda: DEFAULT_RSS_FEEDS)
    auto_approve_threshold: float = 0.82
    archive_unused_days: int = 60
    trend_ttl_days: int = 7
    fact_refresh_days: int = 30
    retrieval_max_items: int = 5
    retrieval_max_tokens: int = 600
    retrieval_budget_ms: float = 50.0
    source_timeout_s: float = 8.0
    circuit_breaker_threshold: int = 4
    circuit_breaker_cooldown_s: float = 300.0
    github_token: str = ""

    @classmethod
    def from_env(cls, overrides: Optional[Dict[str, object]] = None) -> "DiscoveryConfig":
        """Load DiscoveryConfig cleanly from environment variables and .env."""
        cfg = cls(
            enabled_default=_env_bool("DISCOVERY_ENABLED_DEFAULT", False),
            searxng_url=_env_str("SEARXNG_URL", "").rstrip("/"),
            daily_max_searches=_env_int("DISCOVERY_DAILY_MAX_SEARCHES", 100, minimum=1, maximum=10000),
            daily_max_pages=_env_int("DISCOVERY_DAILY_MAX_PAGES", 200, minimum=1, maximum=20000),
            daily_max_llm_calls=_env_int("DISCOVERY_DAILY_MAX_LLM_CALLS", 150, minimum=1, maximum=10000),
            max_storage_mb=_env_int("DISCOVERY_MAX_STORAGE_MB", 100, minimum=1, maximum=5000),
            idle_seconds=_env_float("DISCOVERY_IDLE_MINUTES", 2.0, minimum=0.05, maximum=1440.0) * 60.0,
            tick_seconds=_env_float("DISCOVERY_TICK_SECONDS", 30.0, minimum=1.0, maximum=3600.0),
            fetch_timeout_s=_env_float("DISCOVERY_FETCH_TIMEOUT_S", 10.0, minimum=1.0, maximum=30.0),
            fetch_max_bytes=_env_int("DISCOVERY_FETCH_MAX_BYTES", 2 * 1024 * 1024, minimum=4096, maximum=10 * 1024 * 1024),
            domain_rate_limit_s=_env_float("DISCOVERY_DOMAIN_RATE_LIMIT_S", 1.0, minimum=0.0, maximum=60.0),
            user_agent=_env_str(
                "DISCOVERY_USER_AGENT",
                "AIVA-DiscoveryBot/1.0 (+https://aivaserve.duckdns.org; personal-assistant-research)",
            ),
            domain_blocklist=tuple(d.lower() for d in _env_csv("DISCOVERY_DOMAIN_BLOCKLIST", ())),
            rss_feeds=_env_csv("DISCOVERY_RSS_FEEDS", DEFAULT_RSS_FEEDS),
            auto_approve_threshold=_env_float("DISCOVERY_AUTO_APPROVE_THRESHOLD", 0.82, minimum=0.1, maximum=1.0),
            archive_unused_days=_env_int("DISCOVERY_ARCHIVE_UNUSED_DAYS", 60, minimum=1, maximum=3650),
            trend_ttl_days=_env_int("DISCOVERY_TREND_TTL_DAYS", 7, minimum=1, maximum=365),
            fact_refresh_days=_env_int("DISCOVERY_FACT_REFRESH_DAYS", 30, minimum=1, maximum=365),
            retrieval_max_items=_env_int("DISCOVERY_RETRIEVAL_MAX_ITEMS", 5, minimum=1, maximum=10),
            retrieval_max_tokens=_env_int("DISCOVERY_RETRIEVAL_MAX_TOKENS", 600, minimum=50, maximum=4000),
            retrieval_budget_ms=_env_float("DISCOVERY_RETRIEVAL_BUDGET_MS", 50.0, minimum=5.0, maximum=500.0),
            source_timeout_s=_env_float("DISCOVERY_SOURCE_TIMEOUT_S", 8.0, minimum=1.0, maximum=30.0),
            circuit_breaker_threshold=_env_int("DISCOVERY_CIRCUIT_BREAKER_THRESHOLD", 4, minimum=1, maximum=50),
            circuit_breaker_cooldown_s=_env_float("DISCOVERY_CIRCUIT_BREAKER_COOLDOWN_S", 300.0, minimum=10.0, maximum=86400.0),
            github_token=_env_str("DISCOVERY_GITHUB_TOKEN", ""),
        )
        if overrides:
            for key, val in overrides.items():
                if hasattr(cfg, key) and val is not None:
                    setattr(cfg, key, val)
        return cfg

    def default_budgets_dict(self) -> Dict[str, int]:
        return {
            "max_searches": int(self.daily_max_searches),
            "max_pages": int(self.daily_max_pages),
            "max_llm_calls": int(self.daily_max_llm_calls),
            "max_storage_mb": int(self.max_storage_mb),
        }
