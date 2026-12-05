"""Unified free web/feed search adapters for AIVA Discovery Mode."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from html import unescape
import re
import time
from typing import Any, Callable, Dict, List, Optional
import urllib.parse
import xml.etree.ElementTree as ET

import requests

from core.discovery.config import DiscoveryConfig
from core.discovery.safe_fetch import RateLimitedError
from core.shared.logger import get_logger

logger = get_logger("DiscoverySearch")

try:
    import feedparser as _feedparser  # type: ignore
except Exception:
    _feedparser = None


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    source: str
    published_at: str = ""


class SearchAdapter(ABC):
    """Base interface with per-source rate limit, timeout, and exponential-backoff retries."""

    name: str = "base"

    def __init__(
        self,
        *,
        rate_limit_s: float = 1.0,
        timeout_s: float = 8.0,
        max_retries: int = 2,
        session: Optional[requests.Session] = None,
        user_agent: str = "AIVA-DiscoveryBot/1.0 (+https://aivaserve.duckdns.org)",
        sleep_fn: Optional[Callable[[float], None]] = None,
    ):
        self.rate_limit_s = max(0.0, float(rate_limit_s))
        self.timeout_s = max(1.0, float(timeout_s))
        self.max_retries = max(0, int(max_retries))
        self.session = session or requests.Session()
        self.user_agent = user_agent
        self._sleep = sleep_fn or time.sleep
        self._last_call = 0.0

    def _respect_rate_limit(self) -> None:
        if self.rate_limit_s <= 0.0:
            return
        now = time.monotonic()
        elapsed = now - self._last_call
        if self._last_call > 0.0 and elapsed < self.rate_limit_s:
            self._sleep(self.rate_limit_s - elapsed)
        self._last_call = time.monotonic()

    def search(self, query: str, limit: int = 5) -> List[SearchResult]:
        clean_q = " ".join(str(query or "").split()).strip()
        if not clean_q:
            return []
        eff_limit = max(1, min(15, int(limit)))

        last_err: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            self._respect_rate_limit()
            try:
                return self._do_search(clean_q, eff_limit)
            except RateLimitedError:
                raise
            except Exception as exc:
                last_err = exc
                if attempt < self.max_retries:
                    self._sleep(0.4 * (2 ** attempt))
        if last_err is not None:
            raise last_err
        return []

    def _get_json(self, url: str, *, params: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        req_headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        resp = self.session.get(url, params=params, headers=req_headers, timeout=self.timeout_s)
        if resp.status_code == 429:
            raise RateLimitedError(f"{self.name} HTTP 429")
        if resp.status_code >= 400:
            raise RuntimeError(f"{self.name} HTTP {resp.status_code}")
        data = resp.json()
        return data if isinstance(data, dict) else {}

    @abstractmethod
    def _do_search(self, query: str, limit: int) -> List[SearchResult]:
        raise NotImplementedError


class SearXNGAdapter(SearchAdapter):
    name = "searxng"

    def __init__(self, base_url: str, **kwargs):
        super().__init__(**kwargs)
        self.base_url = (base_url or "").strip().rstrip("/")

    def _do_search(self, query: str, limit: int) -> List[SearchResult]:
        if not self.base_url:
            return []
        data = self._get_json(
            f"{self.base_url}/search",
            params={"q": query, "format": "json", "language": "en"},
        )
        out: List[SearchResult] = []
        for item in (data.get("results") or [])[:limit]:
            u = str(item.get("url") or "").strip()
            if not u.startswith(("http://", "https://")):
                continue
            out.append(
                SearchResult(
                    title=str(item.get("title") or u).strip(),
                    url=u,
                    snippet=str(item.get("content") or "").strip()[:400],
                    source=self.name,
                    published_at=str(item.get("publishedDate") or ""),
                )
            )
        return out


class WikipediaAdapter(SearchAdapter):
    name = "wikipedia"

    def _do_search(self, query: str, limit: int) -> List[SearchResult]:
        data = self._get_json(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": limit,
                "format": "json",
                "utf8": "1",
            },
        )
        hits = ((data.get("query") or {}).get("search") or [])[:limit]
        out: List[SearchResult] = []
        for h in hits:
            title = str(h.get("title") or "").strip()
            if not title:
                continue
            slug = urllib.parse.quote(title.replace(" ", "_"), safe="/:_()-")
            raw_snip = unescape(str(h.get("snippet") or ""))
            clean_snip = " ".join(re.sub(r"<[^>]+>", " ", raw_snip).split())
            out.append(
                SearchResult(
                    title=title,
                    url=f"https://en.wikipedia.org/wiki/{slug}",
                    snippet=clean_snip[:400],
                    source=self.name,
                    published_at=str(h.get("timestamp") or ""),
                )
            )
        return out


class HackerNewsAdapter(SearchAdapter):
    name = "hackernews"

    def _do_search(self, query: str, limit: int) -> List[SearchResult]:
        data = self._get_json(
            "https://hn.algolia.com/api/v1/search",
            params={"query": query, "tags": "story", "hitsPerPage": limit},
        )
        out: List[SearchResult] = []
        for h in (data.get("hits") or [])[:limit]:
            obj_id = str(h.get("objectID") or "").strip()
            url = str(h.get("url") or "").strip()
            if not url and obj_id:
                url = f"https://news.ycombinator.com/item?id={obj_id}"
            if not url.startswith(("http://", "https://")):
                continue
            title = str(h.get("title") or h.get("story_title") or url).strip()
            snip = str(h.get("story_text") or "").strip()
            if not snip:
                pts = h.get("points") or 0
                cmts = h.get("num_comments") or 0
                snip = f"HN discussion ({pts} points, {cmts} comments)"
            out.append(
                SearchResult(
                    title=title,
                    url=url,
                    snippet=" ".join(re.sub(r"<[^>]+>", " ", snip).split())[:400],
                    source=self.name,
                    published_at=str(h.get("created_at") or ""),
                )
            )
        return out


class StackExchangeAdapter(SearchAdapter):
    name = "stackexchange"

    def _do_search(self, query: str, limit: int) -> List[SearchResult]:
        data = self._get_json(
            "https://api.stackexchange.com/2.3/search/advanced",
            params={
                "order": "desc",
                "sort": "relevance",
                "q": query,
                "site": "stackoverflow",
                "pagesize": limit,
            },
        )
        if data.get("backoff"):
            raise RateLimitedError(f"stackexchange backoff {data.get('backoff')}s")
        if data.get("error_id") == 502:
            raise RateLimitedError("stackexchange throttle 502")
        out: List[SearchResult] = []
        for item in (data.get("items") or [])[:limit]:
            link = str(item.get("link") or "").strip()
            if not link.startswith(("http://", "https://")):
                continue
            tags = ", ".join(str(t) for t in (item.get("tags") or [])[:5])
            title = unescape(str(item.get("title") or link)).strip()
            score = item.get("score") or 0
            ans = item.get("answer_count") or 0
            snip = f"StackOverflow score={score}, answers={ans}" + (f", tags=[{tags}]" if tags else "")
            out.append(
                SearchResult(
                    title=title,
                    url=link,
                    snippet=snip,
                    source=self.name,
                )
            )
        return out


class GitHubSearchAdapter(SearchAdapter):
    name = "github"

    def __init__(self, token: str = "", **kwargs):
        super().__init__(**kwargs)
        self.token = (token or "").strip()

    def _do_search(self, query: str, limit: int) -> List[SearchResult]:
        headers: Dict[str, str] = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = self._get_json(
            "https://api.github.com/search/repositories",
            params={"q": query, "sort": "stars", "order": "desc", "per_page": limit},
            headers=headers,
        )
        out: List[SearchResult] = []
        for repo in (data.get("items") or [])[:limit]:
            html_url = str(repo.get("html_url") or "").strip()
            if not html_url.startswith(("http://", "https://")):
                continue
            name = str(repo.get("full_name") or repo.get("name") or html_url).strip()
            desc = str(repo.get("description") or "").strip()
            stars = repo.get("stargazers_count") or 0
            snip = f"{desc} (stars={stars})" if desc else f"GitHub repository ({stars} stars)"
            out.append(
                SearchResult(
                    title=name,
                    url=html_url,
                    snippet=snip[:400],
                    source=self.name,
                    published_at=str(repo.get("updated_at") or ""),
                )
            )
        return out


def _parse_feed_xml(xml_text: str) -> List[SearchResult]:
    """Parse RSS 2.0 or Atom feed XML cleanly via feedparser or stdlib ElementTree."""
    out: List[SearchResult] = []
    if _feedparser is not None:
        parsed = _feedparser.parse(xml_text)
        for ent in getattr(parsed, "entries", []) or []:
            link = str(ent.get("link") or "").strip()
            if not link.startswith(("http://", "https://")):
                continue
            title = str(ent.get("title") or link).strip()
            summ = str(ent.get("summary") or ent.get("description") or "").strip()
            clean_s = " ".join(re.sub(r"<[^>]+>", " ", unescape(summ)).split())[:400]
            out.append(
                SearchResult(
                    title=title,
                    url=link,
                    snippet=clean_s,
                    source="rss",
                    published_at=str(ent.get("published") or ent.get("updated") or ""),
                )
            )
        if out:
            return out

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    def _local(tag: str) -> str:
        return tag.split("}", 1)[-1].lower() if "}" in tag else tag.lower()

    for elem in root.iter():
        tag_name = _local(elem.tag)
        if tag_name not in ("item", "entry"):
            continue
        title = ""
        link = ""
        summary = ""
        pub = ""
        for child in elem:
            ctag = _local(child.tag)
            if ctag == "title" and child.text:
                title = child.text.strip()
            elif ctag == "link":
                href = (child.attrib.get("href") or "").strip()
                link = href or (child.text.strip() if child.text else "")
            elif ctag in ("description", "summary", "content") and not summary:
                summary = "".join(child.itertext()).strip()
            elif ctag in ("pubdate", "published", "updated") and child.text and not pub:
                pub = child.text.strip()
        if link.startswith(("http://", "https://")):
            clean_s = " ".join(re.sub(r"<[^>]+>", " ", unescape(summary)).split())[:400]
            out.append(
                SearchResult(
                    title=title or link,
                    url=link,
                    snippet=clean_s,
                    source="rss",
                    published_at=pub,
                )
            )
    return out


class RSSAdapter(SearchAdapter):
    name = "rss"

    def __init__(self, feed_urls: Optional[List[str]] = None, **kwargs):
        super().__init__(**kwargs)
        self.feed_urls = [str(u).strip() for u in (feed_urls or []) if str(u).strip().startswith(("http://", "https://"))]

    def _do_search(self, query: str, limit: int) -> List[SearchResult]:
        if not self.feed_urls:
            return []
        from core.agent.tools.web_fetch import validate_url_for_ssrf

        q_tokens = {t.lower() for t in re.findall(r"[a-zA-Z0-9]{3,}", query)}
        scored: List[tuple[int, SearchResult]] = []
        for feed_url in self.feed_urls[:8]:
            cur_feed = feed_url
            resp = None
            for _hop in range(4):
                valid, _, _ = validate_url_for_ssrf(cur_feed)
                if not valid:
                    resp = None
                    break
                resp = self.session.get(
                    cur_feed,
                    headers={"User-Agent": self.user_agent, "Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml"},
                    allow_redirects=False,
                    timeout=self.timeout_s,
                )
                if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("Location"):
                    cur_feed = urllib.parse.urljoin(cur_feed, resp.headers["Location"])
                    continue
                break
            if resp is None:
                continue
            if resp.status_code == 429:
                raise RateLimitedError("rss HTTP 429")
            if resp.status_code >= 400:
                continue
            entries = _parse_feed_xml(resp.text or "")
            for entry in entries[:25]:
                hay = f"{entry.title} {entry.snippet}".lower()
                hits = sum(1 for tok in q_tokens if tok in hay)
                if hits > 0 or not q_tokens:
                    scored.append((hits, entry))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:limit]]


class SearchManager:
    """Aggregates multiple free SearchAdapters with strict isolation of per-source failures."""

    def __init__(
        self,
        config: Optional[DiscoveryConfig] = None,
        adapters: Optional[List[SearchAdapter]] = None,
    ):
        self.config = config or DiscoveryConfig.from_env()
        if adapters is not None:
            self.adapters = list(adapters)
        else:
            self.adapters = self._build_default_adapters(self.config)

    @staticmethod
    def _build_default_adapters(cfg: DiscoveryConfig) -> List[SearchAdapter]:
        adapters: List[SearchAdapter] = []
        if cfg.searxng_url:
            adapters.append(
                SearXNGAdapter(
                    cfg.searxng_url,
                    rate_limit_s=0.5,
                    timeout_s=cfg.source_timeout_s,
                    user_agent=cfg.user_agent,
                )
            )
        adapters.extend([
            WikipediaAdapter(rate_limit_s=1.0, timeout_s=cfg.source_timeout_s, user_agent=cfg.user_agent),
            HackerNewsAdapter(rate_limit_s=1.0, timeout_s=cfg.source_timeout_s, user_agent=cfg.user_agent),
            StackExchangeAdapter(rate_limit_s=1.5, timeout_s=cfg.source_timeout_s, user_agent=cfg.user_agent),
            GitHubSearchAdapter(token=cfg.github_token, rate_limit_s=2.0, timeout_s=cfg.source_timeout_s, user_agent=cfg.user_agent),
            RSSAdapter(feed_urls=list(cfg.rss_feeds), rate_limit_s=1.0, timeout_s=cfg.source_timeout_s, user_agent=cfg.user_agent),
        ])
        return adapters

    def search_all(
        self,
        query: str,
        *,
        limit_per_source: int = 3,
        max_total: int = 10,
    ) -> Dict[str, Any]:
        """Query all configured adapters; one failing source never aborts the run."""
        results: List[SearchResult] = []
        seen_urls = set()
        errors: List[str] = []
        rate_limited = False
        searches_executed = 0

        for adapter in self.adapters:
            # Skip unconfigured SearXNG or RSS cleanly without counting failed searches
            if isinstance(adapter, SearXNGAdapter) and not adapter.base_url:
                continue
            if isinstance(adapter, RSSAdapter) and not adapter.feed_urls:
                continue
            searches_executed += 1
            try:
                hits = adapter.search(query, limit=limit_per_source)
                for h in hits:
                    norm_u = (h.url or "").split("#", 1)[0].strip()
                    if not norm_u or norm_u in seen_urls:
                        continue
                    seen_urls.add(norm_u)
                    results.append(h)
                    if len(results) >= max_total:
                        break
            except RateLimitedError as rle:
                rate_limited = True
                errors.append(f"{adapter.name}:rate_limited:{rle}")
                logger.warning(f"[DiscoverySearch] adapter={adapter.name} rate limited")
            except Exception as exc:
                errors.append(f"{adapter.name}:{type(exc).__name__}")
                logger.warning(f"[DiscoverySearch] adapter={adapter.name} failed ({type(exc).__name__})")
            if len(results) >= max_total:
                break

        return {
            "results": results,
            "searches_executed": searches_executed,
            "errors": errors,
            "rate_limited": rate_limited,
        }
