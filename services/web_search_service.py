"""Free-tier web search pipeline with query rewrite, DDG/Brave/Tavily providers, page extraction & TTL cache."""

import asyncio
from dataclasses import dataclass, field
from html import unescape
import os
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.parse

import requests

from core.agent.tools.web_fetch import fetch_url_safely
from core.shared.config_loader import load_secrets
from core.shared.logger import get_logger

logger = get_logger("WebSearchPipeline")

_TIME_SENSITIVE_RE = re.compile(
    r"\b(?:today|tonight|yesterday|last\s+night|latest|breaking|news|score|scores|match|won|winner|"
    r"weather|forecast|temperature|price|stock|share\s+price|crypto|bitcoin|exchange\s+rate|live|current|202\d)\b",
    re.IGNORECASE,
)


def is_time_sensitive_query(query: str) -> bool:
    return bool(_TIME_SENSITIVE_RE.search(query or ""))


def get_cache_ttl_seconds(query: str) -> float:
    """Short minutes TTL for time-sensitive queries; hours TTL for general facts."""
    if is_time_sensitive_query(query):
        try:
            mins = float(os.getenv("AIVA_NEWS_CACHE_TTL_MINUTES", "15"))
        except (TypeError, ValueError):
            mins = 15.0
        return max(60.0, mins * 60.0)
    try:
        hrs = float(os.getenv("AIVA_KNOWLEDGE_CACHE_TTL_HOURS", "24"))
    except (TypeError, ValueError):
        hrs = 24.0
    return max(300.0, hrs * 3600.0)


def rewrite_search_queries(topic: str, max_queries: int = 3) -> List[str]:
    """Rewrite a user question into 1-3 short targeted search queries."""
    raw = " ".join((topic or "").split()).strip(" ?.!\"'")
    if not raw:
        return []

    queries: List[str] = []

    def _add(q: str) -> None:
        clean = " ".join(q.split()).strip(" ,.-?!")
        if clean and clean.lower() not in {x.lower() for x in queries}:
            queries.append(clean[:140])

    # Clean conversational fillers -> core query
    stripped = re.sub(
        r"^(?:please\s+|can\s+you\s+|could\s+you\s+)?(?:search(?:\s+the\s+web)?\s+(?:for|about)|"
        r"look\s+up|find\s+(?:out\s+)?(?:about|information\s+on)|tell\s+me\s+about|"
        r"what\s+is\s+the\s+latest\s+on|who\s+won|what\s+happened\s+(?:in|with))\s+",
        "",
        raw,
        flags=re.IGNORECASE,
    ).strip()

    if stripped and stripped.lower() != raw.lower():
        _add(stripped)
    _add(raw)

    # Split compound sub-questions into targeted queries when helpful
    parts = [p.strip() for p in re.split(r"\b(?:and|vs\.?|versus|compared\s+to)\b", stripped or raw, flags=re.I) if len(p.strip()) >= 5]
    if len(parts) == 2:
        _add(f"{parts[0]} {parts[1]}")

    return queries[: max(1, min(3, max_queries))]


def _parse_ddg_html(html_text: str, limit: int = 5) -> List[Dict[str, str]]:
    """Extract clean result dicts from DuckDuckGo HTML search page."""
    results: List[Dict[str, str]] = []
    if not html_text:
        return results

    link_re = re.compile(
        r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>',
        re.IGNORECASE,
    )
    snip_re = re.compile(
        r'<a[^>]+class="result__snippet"[^>]*>([\s\S]*?)</a>|<div[^>]+class="result__snippet"[^>]*>([\s\S]*?)</div>',
        re.IGNORECASE,
    )
    links = link_re.findall(html_text)
    snips = snip_re.findall(html_text)

    for idx, (href, raw_title) in enumerate(links[:limit]):
        url = unescape(href).strip()
        if "duckduckgo.com/l/?" in url:
            parsed = urllib.parse.urlparse(url)
            uddg = urllib.parse.parse_qs(parsed.query).get("uddg")
            if uddg:
                url = uddg[0]
        title = re.sub(r"<[^>]+>", " ", unescape(raw_title))
        title = " ".join(title.split()).strip()
        snippet = ""
        if idx < len(snips):
            raw_s = snips[idx][0] or snips[idx][1] or ""
            snippet = " ".join(re.sub(r"<[^>]+>", " ", unescape(raw_s)).split()).strip()
        if url.startswith(("http://", "https://")):
            results.append({"title": title or url, "url": url, "content": snippet})
    return results


def _search_duckduckgo_sync(query: str, max_results: int = 5, timeout_s: float = 8.0) -> List[Dict[str, str]]:
    """Free unauthenticated DuckDuckGo search via HTML endpoint (with Instant Answer fallback)."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; AIVA-Research/1.0)"}
    try:
        resp = requests.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers=headers,
            timeout=timeout_s,
        )
        if resp.status_code == 200:
            parsed = _parse_ddg_html(resp.text, limit=max_results)
            if parsed:
                return parsed
    except Exception as err:
        logger.debug(f"DDG HTML search failed: {err}")

    try:
        resp = requests.get(
            "https://api.duckduckgo.com/",
            params={"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"},
            headers=headers,
            timeout=timeout_s,
        )
        if resp.status_code == 200:
            data = resp.json()
            out: List[Dict[str, str]] = []
            if data.get("AbstractText") and data.get("AbstractURL"):
                out.append({
                    "title": data.get("Heading") or query,
                    "url": data["AbstractURL"],
                    "content": data["AbstractText"],
                })
            for rt in data.get("RelatedTopics") or []:
                if isinstance(rt, dict) and rt.get("Text") and rt.get("FirstURL"):
                    out.append({
                        "title": rt["Text"][:80],
                        "url": rt["FirstURL"],
                        "content": rt["Text"],
                    })
                if len(out) >= max_results:
                    break
            return out
    except Exception as err:
        logger.debug(f"DDG Instant API search failed: {err}")
    return []


def _search_brave_sync(query: str, api_key: str, max_results: int = 5, timeout_s: float = 8.0) -> List[Dict[str, str]]:
    if not api_key:
        return []
    try:
        resp = requests.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": max(1, min(10, max_results))},
            headers={"Accept": "application/json", "X-Subscription-Token": api_key},
            timeout=timeout_s,
        )
        if resp.status_code != 200:
            return []
        data = resp.json()
        web_items = ((data.get("web") or {}).get("results") or [])[:max_results]
        return [
            {
                "title": str(it.get("title") or "").strip(),
                "url": str(it.get("url") or "").strip(),
                "content": str(it.get("description") or "").strip(),
            }
            for it in web_items
            if it.get("url")
        ]
    except Exception as err:
        logger.debug(f"Brave search failed: {err}")
        return []


def detect_source_conflicts(results: List[Dict[str, Any]]) -> Optional[str]:
    """Detect conflicting headline claims (e.g. different scores/years/winners) across sources."""
    if len(results) < 2:
        return None
    score_sets: List[Tuple[str, str]] = []
    for r in results[:4]:
        txt = f"{r.get('title', '')} {r.get('content', '')}"
        m_score = re.search(r"\b(\d{1,3}\s*[-:]\s*\d{1,3})\b", txt)
        if m_score:
            norm = re.sub(r"\s+", "", m_score.group(1))
            src = r.get("title") or r.get("url") or "source"
            score_sets.append((norm, src))
    distinct_scores = {s[0] for s in score_sets}
    if len(distinct_scores) >= 2:
        examples = ", ".join(f"{s[1]} ({s[0]})" for s in score_sets[:2])
        return f"Sources report differing figures: {examples}."
    return None


def format_for_whatsapp(summary: str, sources: List[Dict[str, Any]]) -> str:
    """Concise WhatsApp-friendly formatting without heavy markdown."""
    text = re.sub(r"```[\s\S]*?```", "", summary or "")
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = text.replace("**", "").strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    body = "\n".join(lines[:6])
    if len(body) > 900:
        body = body[:897].rstrip() + "..."
    if sources:
        src_labels = []
        for s in sources[:3]:
            title = str(s.get("title") or "").strip()
            url = str(s.get("url") or "").strip()
            host = urllib.parse.urlparse(url).netloc.replace("www.", "") if url else ""
            src_labels.append(f"{title[:40]} ({host})" if host and title else (host or title))
        src_clean = ", ".join(x for x in src_labels if x)
        if src_clean:
            body = f"{body}\nSources: {src_clean}"
    return body


@dataclass
class _CacheEntry:
    payload: Dict[str, Any]
    expires_at: float


class WebSearchPipeline:
    """Multi-provider free web search pipeline with TTL query cache and page extraction."""

    def __init__(
        self,
        *,
        tavily_service: Any = None,
        ddg_fn: Optional[Callable[[str, int], Any]] = None,
        brave_fn: Optional[Callable[[str, str, int], Any]] = None,
        fetch_fn: Optional[Callable[[str], Any]] = None,
    ):
        self.tavily_service = tavily_service
        self._ddg_fn = ddg_fn or (lambda q, n: _search_duckduckgo_sync(q, max_results=n))
        self._brave_fn = brave_fn
        self._fetch_fn = fetch_fn or fetch_url_safely
        self._cache: Dict[str, _CacheEntry] = {}

    def _cache_key(self, topic: str) -> str:
        return " ".join((topic or "").lower().split()).strip()

    def get_cached(self, topic: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        cur = now if now is not None else time.time()
        entry = self._cache.get(self._cache_key(topic))
        if not entry or cur > entry.expires_at:
            self._cache.pop(self._cache_key(topic), None)
            return None
        cached = dict(entry.payload)
        cached["cached"] = True
        cached["fresh"] = False
        return cached

    def set_cached(self, topic: str, payload: Dict[str, Any], now: Optional[float] = None) -> None:
        cur = now if now is not None else time.time()
        ttl_s = get_cache_ttl_seconds(topic)
        self._cache[self._cache_key(topic)] = _CacheEntry(
            payload=dict(payload),
            expires_at=cur + ttl_s,
        )

    async def _run_provider_query(self, q: str, max_results: int = 5) -> List[Dict[str, Any]]:
        # 1. Tavily (if configured & has key/client)
        if self.tavily_service is not None:
            has_client = getattr(self.tavily_service, "client", True)
            if has_client is not None:
                try:
                    raw = self.tavily_service.search(q, max_results=max_results)
                    if asyncio.iscoroutine(raw) or hasattr(raw, "__await__"):
                        raw = await raw
                    items = list(raw.get("results") or []) if isinstance(raw, dict) else (list(raw) if isinstance(raw, list) else [])
                    if items:
                        return items[:max_results]
                except Exception as err:
                    logger.debug(f"Tavily query error: {err}")

        # 2. Brave Search API (free tier if key configured)
        secrets = load_secrets()
        brave_key = (os.getenv("BRAVE_SEARCH_API_KEY") or secrets.get("brave_search_api_key") or "").strip()
        if brave_key or self._brave_fn is not None:
            try:
                fn = self._brave_fn or (lambda query, key, n: _search_brave_sync(query, key, max_results=n))
                raw = await asyncio.to_thread(fn, q, brave_key, max_results)
                if raw:
                    return list(raw)[:max_results]
            except Exception as err:
                logger.debug(f"Brave query error: {err}")

        # 3. Free DuckDuckGo fallback (no API key needed)
        try:
            raw = await asyncio.to_thread(self._ddg_fn, q, max_results)
            if raw:
                return list(raw)[:max_results]
        except Exception as err:
            logger.debug(f"DDG query error: {err}")
        return []

    async def search_and_extract(
        self,
        topic: str,
        *,
        max_results: int = 5,
        extract_pages: int = 2,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        if not force_refresh:
            hit = self.get_cached(topic)
            if hit is not None:
                return hit

        sub_queries = rewrite_search_queries(topic, max_queries=3)
        merged: List[Dict[str, Any]] = []
        seen_urls = set()

        for q in sub_queries:
            items = await self._run_provider_query(q, max_results=max_results)
            for it in items:
                if not isinstance(it, dict):
                    continue
                url = str(it.get("url") or "").strip()
                if url and url in seen_urls:
                    continue
                if url:
                    seen_urls.add(url)
                merged.append(dict(it))
                if len(merged) >= max_results:
                    break
            if len(merged) >= max_results:
                break

        # Fetch & extract main text of top pages when snippets are short (skip RFC-2606 .example hosts)
        if extract_pages > 0 and merged:
            to_fetch = []
            for it in merged[:extract_pages]:
                u = str(it.get("url") or "")
                host = urllib.parse.urlparse(u).hostname or ""
                if not u or host.endswith((".example", ".example.org", ".example.com", ".test", ".invalid")):
                    continue
                if len(str(it.get("content") or "")) < 350:
                    to_fetch.append(it)
            if to_fetch:
                async def _safe_extract(item):
                    try:
                        res = self._fetch_fn(item["url"])
                        if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
                            res = await res
                        if isinstance(res, dict) and res.get("status") == "success" and res.get("content"):
                            item["extracted_text"] = str(res["content"])[:1500]
                    except Exception:
                        pass

                await asyncio.gather(*(_safe_extract(it) for it in to_fetch))

        conflict_note = detect_source_conflicts(merged)
        out = {
            "query": topic,
            "rewritten_queries": sub_queries,
            "results": merged[:max_results],
            "conflict_note": conflict_note,
            "ttl_seconds": get_cache_ttl_seconds(topic),
            "cached": False,
            "fresh": True,
        }
        if merged:
            self.set_cached(topic, out)
        return out
