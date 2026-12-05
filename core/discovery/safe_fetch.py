"""SSRF-safe HTTP fetcher, robots.txt guard, per-domain rate limiter, paywall filter, and main-text extractor."""

from collections import deque
from dataclasses import dataclass
from html.parser import HTMLParser
import os
import re
import threading
import time
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional, Set, Tuple
import urllib.parse
import urllib.robotparser

import requests

from core.agent.tools.web_fetch import validate_url_for_ssrf
from core.discovery.config import DiscoveryConfig
from core.shared.logger import get_logger

logger = get_logger("DiscoverySafeFetch")

try:
    import trafilatura as _trafilatura  # type: ignore
except Exception:
    _trafilatura = None

try:
    from lxml import html as _lxml_html  # type: ignore
except Exception:
    _lxml_html = None

MAX_REDIRECTS = 5

_LOGIN_PATH_RE = re.compile(
    r"/(?:login|signin|sign-in|log-in|auth|oauth|sso|register|signup|paywall|subscribe|checkout)(?:/|$|\?)",
    re.IGNORECASE,
)

_PAYWALL_MARKERS = (
    "subscribe to continue reading",
    "sign in to continue reading",
    "log in to read the full",
    "members-only story",
    "create a free account to read",
    "already a subscriber? sign in",
    "this article is for subscribers only",
    "unlock the full article",
)

_BOILERPLATE_TAGS = frozenset({"script", "style", "noscript", "svg", "iframe", "nav", "footer", "header", "aside", "form"})


class RateLimitedError(RuntimeError):
    """Raised or signaled when an upstream returns HTTP 429."""


@dataclass
class FetchResult:
    status: str  # ok | blocked | skipped | error | rate_limited
    url: str
    domain: str
    title: str = ""
    text: str = ""
    content_bytes: int = 0
    reason: str = ""
    status_code: int = 0


class DomainRateLimiter:
    """Thread-safe minimum-interval limiter per hostname (default 1 request/sec)."""

    def __init__(self, min_interval_s: float = 1.0, sleep_fn: Optional[Callable[[float], None]] = None, clock_fn: Optional[Callable[[], float]] = None):
        self.min_interval_s = max(0.0, float(min_interval_s))
        self._sleep = sleep_fn or time.sleep
        self._clock = clock_fn or time.monotonic
        self._lock = threading.Lock()
        self._last_hit: Dict[str, float] = {}

    def acquire(self, domain: str) -> None:
        if self.min_interval_s <= 0.0:
            return
        host = (domain or "").strip().lower()
        if not host:
            return
        while True:
            with self._lock:
                now = self._clock()
                prev = self._last_hit.get(host)
                if prev is None or (now - prev) >= self.min_interval_s:
                    self._last_hit[host] = now
                    return
                wait_s = self.min_interval_s - (now - prev)
            self._sleep(min(wait_s, self.min_interval_s))


class RobotsCache:
    """Cached robots.txt evaluator backed by urllib.robotparser and SSRF-validated fetching."""

    def __init__(self, ttl_s: float = 3600.0):
        self.ttl_s = max(60.0, float(ttl_s))
        self._lock = threading.Lock()
        self._cache: Dict[str, Tuple[float, Optional[urllib.robotparser.RobotFileParser], bool]] = {}

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def is_allowed(
        self,
        url: str,
        user_agent: str,
        *,
        http_get: Callable[..., requests.Response],
        rate_limiter: DomainRateLimiter,
        timeout_s: float = 8.0,
    ) -> Tuple[bool, str]:
        parsed = urllib.parse.urlsplit(url)
        scheme = (parsed.scheme or "").lower()
        netloc = (parsed.netloc or "").lower()
        if not scheme or not netloc:
            return False, "invalid_url"
        robots_url = f"{scheme}://{netloc}/robots.txt"

        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(netloc)
            if cached and now < cached[0]:
                _, parser, allow_all = cached
                if parser is not None:
                    return (parser.can_fetch(user_agent, url), "robots_txt_disallow" if not parser.can_fetch(user_agent, url) else "")
                return (allow_all, "" if allow_all else "robots_txt_forbidden")

        valid, reason, _ = validate_url_for_ssrf(robots_url)
        if not valid:
            return False, f"ssrf_blocked_robots: {reason}"

        rate_limiter.acquire(parsed.hostname or netloc)
        try:
            resp = http_get(
                robots_url,
                headers={"User-Agent": user_agent},
                allow_redirects=False,
                timeout=min(timeout_s, 6.0),
            )
            if resp.status_code == 200:
                rp = urllib.robotparser.RobotFileParser()
                rp.set_url(robots_url)
                rp.parse((resp.text or "").splitlines())
                with self._lock:
                    self._cache[netloc] = (now + self.ttl_s, rp, True)
                allowed = rp.can_fetch(user_agent, url)
                return allowed, "" if allowed else "robots_txt_disallow"
            if resp.status_code in (401, 403):
                with self._lock:
                    self._cache[netloc] = (now + self.ttl_s, None, False)
                return False, f"robots_http_{resp.status_code}"
            # 404 / 410 / other non-restrictive status -> allowed per RFC 9309
            with self._lock:
                self._cache[netloc] = (now + self.ttl_s, None, True)
            return True, ""
        except Exception:
            # Fail open ONLY on unreachable robots.txt timeout; keep short TTL
            with self._lock:
                self._cache[netloc] = (now + 300.0, None, True)
            return True, ""


class _MainTextHTMLParser(HTMLParser):
    """Fallback main-text HTML parser when trafilatura is not installed."""

    def __init__(self):
        super().__init__()
        self._ignore_depth = 0
        self._in_title = False
        self._title_parts: List[str] = []
        self._parts: List[str] = []
        self._block_tags = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "article", "section", "main", "blockquote", "pre", "tr", "br", "div"}

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        t = tag.lower()
        if t in _BOILERPLATE_TAGS:
            self._ignore_depth += 1
        elif t == "title":
            self._in_title = True
        elif t in self._block_tags:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _BOILERPLATE_TAGS and self._ignore_depth > 0:
            self._ignore_depth -= 1
        elif t == "title":
            self._in_title = False
        elif t in self._block_tags:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._ignore_depth > 0:
            return
        if self._in_title:
            self._title_parts.append(data)
            return
        self._parts.append(data)

    def result(self) -> Tuple[str, str]:
        title = " ".join("".join(self._title_parts).split()).strip()
        raw = "".join(self._parts)
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
        clean_lines = [ln for ln in lines if ln]
        return title, "\n".join(clean_lines)


def _decode_bytes(content_bytes: bytes, content_type: str) -> str:
    encoding = "utf-8"
    low_ct = (content_type or "").lower()
    if "charset=" in low_ct:
        part = low_ct.split("charset=", 1)[1].split(";", 1)[0].strip("\"' ")
        if part:
            encoding = part
    try:
        return content_bytes.decode(encoding, errors="replace")
    except Exception:
        return content_bytes.decode("utf-8", errors="replace")


def extract_main_text(content_bytes: bytes, content_type: str, url: str = "") -> Tuple[str, str]:
    """Extract main readable text + title using trafilatura (if available) or lxml/HTMLParser fallback."""
    raw_text = _decode_bytes(content_bytes, content_type)
    low_ct = (content_type or "").lower()
    looks_html = "html" in low_ct or "<html" in raw_text[:600].lower() or "<body" in raw_text[:800].lower()

    if not looks_html:
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw_text.splitlines()]
        clean = "\n".join(ln for ln in lines if ln)
        first_line = clean.splitlines()[0][:120] if clean else ""
        return first_line, clean

    # 1. Preferred extractor: trafilatura if installed
    if _trafilatura is not None:
        try:
            extracted = _trafilatura.extract(raw_text, url=url or None, include_comments=False, favor_precision=True)
            title = ""
            if _lxml_html is not None:
                try:
                    doc = _lxml_html.fromstring(raw_text)
                    t_els = doc.xpath("//title/text()")
                    if t_els:
                        title = " ".join(str(t_els[0]).split()).strip()
                except Exception:
                    pass
            if extracted and len(extracted.strip()) >= 80:
                return title, extracted.strip()
        except Exception:
            pass

    # 2. LXML readability-style main-content extraction
    if _lxml_html is not None:
        try:
            doc = _lxml_html.fromstring(raw_text)
            title_els = doc.xpath("//title/text()")
            title = " ".join(str(title_els[0]).split()).strip() if title_els else ""
            for bad in doc.xpath("//script|//style|//noscript|//svg|//iframe|//nav|//footer|//header|//aside|//form"):
                parent = bad.getparent()
                if parent is not None:
                    parent.remove(bad)
            main_candidates = doc.xpath("//article|//main|//*[@role='main']")
            root_node = max(main_candidates, key=lambda el: len(" ".join(el.itertext()))) if main_candidates else doc
            text_raw = "\n".join(ln.strip() for ln in root_node.itertext() if ln and ln.strip())
            text_clean = re.sub(r"\n{2,}", "\n", text_raw).strip()
            if len(text_clean) >= 40:
                return title, text_clean
        except Exception:
            pass

    # 3. Built-in HTMLParser fallback
    parser = _MainTextHTMLParser()
    try:
        parser.feed(raw_text)
        return parser.result()
    except Exception:
        stripped = re.sub(r"(?is)<(?:script|style)[^>]*>.*?</(?:script|style)>", " ", raw_text)
        stripped = re.sub(r"<[^>]+>", " ", stripped)
        return "", " ".join(stripped.split())


def is_paywall_or_login_page(url: str, raw_text_preview: str, extracted_text: str) -> Tuple[bool, str]:
    """Detect paywall metadata, login walls, and subscription gates."""
    parsed = urllib.parse.urlsplit(url or "")
    if _LOGIN_PATH_RE.search(parsed.path or ""):
        return True, "login_or_paywall_url"

    low_raw = (raw_text_preview or "")[:12000].lower()
    if re.search(r'"isaccessibleforfree"\s*:\s*(?:"?false"?|false)', low_raw):
        return True, "schema_paywall"

    low_ext = (extracted_text or "").lower()
    if len(extracted_text or "") < 900:
        for marker in _PAYWALL_MARKERS:
            if marker in low_ext or marker in low_raw:
                return True, f"paywall_marker:{marker[:24]}"
        if 'type="password"' in low_raw and len(extracted_text or "") < 400:
            return True, "login_form"
    return False, ""


def is_domain_blocked(hostname: str, blocklist: Iterable[str]) -> bool:
    host = (hostname or "").strip().lower().rstrip(".")
    if not host:
        return True
    for blocked in blocklist or ():
        dom = str(blocked).strip().lower().lstrip(".")
        if not dom:
            continue
        if host == dom or host.endswith("." + dom):
            return True
    return False


class SafeFetcher:
    """Safe web page fetcher with SSRF guard, redirect re-validation, robots.txt, rate limit, and 2MB/10s caps."""

    def __init__(
        self,
        config: Optional[DiscoveryConfig] = None,
        *,
        session: Optional[requests.Session] = None,
        rate_limiter: Optional[DomainRateLimiter] = None,
        robots_cache: Optional[RobotsCache] = None,
    ):
        self.config = config or DiscoveryConfig.from_env()
        self.session = session or requests.Session()
        self.rate_limiter = rate_limiter or DomainRateLimiter(min_interval_s=self.config.domain_rate_limit_s)
        self.robots_cache = robots_cache or RobotsCache()

    def fetch(self, url: str) -> FetchResult:
        current_url = (url or "").strip()
        parsed_init = urllib.parse.urlsplit(current_url)
        domain = (parsed_init.hostname or "").lower()

        extra_blocklist: Tuple[str, ...] = tuple(self.config.domain_blocklist or ())

        redirect_count = 0
        while redirect_count <= MAX_REDIRECTS:
            parsed_cur = urllib.parse.urlsplit(current_url)
            cur_scheme = (parsed_cur.scheme or "").lower()
            cur_domain = (parsed_cur.hostname or "").lower()

            if cur_scheme not in ("http", "https") or not cur_domain:
                return FetchResult(
                    status="blocked",
                    url=current_url,
                    domain=cur_domain,
                    reason=f"ssrf_blocked: unsupported scheme or missing host '{cur_scheme}'",
                )

            if is_domain_blocked(cur_domain, extra_blocklist):
                return FetchResult(status="blocked", url=current_url, domain=cur_domain, reason="domain_blocklisted")

            valid, reason, _ = validate_url_for_ssrf(current_url)
            if not valid:
                return FetchResult(status="blocked", url=current_url, domain=cur_domain, reason=f"ssrf_blocked: {reason}")

            if _LOGIN_PATH_RE.search(parsed_cur.path or ""):
                return FetchResult(status="skipped", url=current_url, domain=cur_domain, reason="login_or_paywall_url")

            robots_ok, robots_reason = self.robots_cache.is_allowed(
                current_url,
                self.config.user_agent,
                http_get=self.session.get,
                rate_limiter=self.rate_limiter,
                timeout_s=self.config.fetch_timeout_s,
            )
            if not robots_ok:
                return FetchResult(status="blocked", url=current_url, domain=cur_domain, reason=robots_reason or "robots_txt_disallow")

            self.rate_limiter.acquire(cur_domain)
            try:
                resp = self.session.get(
                    current_url,
                    headers={
                        "User-Agent": self.config.user_agent,
                        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
                    },
                    allow_redirects=False,
                    stream=True,
                    timeout=self.config.fetch_timeout_s,
                )
            except requests.exceptions.Timeout:
                return FetchResult(
                    status="error",
                    url=current_url,
                    domain=cur_domain,
                    reason=f"timeout_after_{self.config.fetch_timeout_s}s",
                )
            except Exception as exc:
                return FetchResult(
                    status="error",
                    url=current_url,
                    domain=cur_domain,
                    reason=f"network_error:{type(exc).__name__}",
                )

            if resp.status_code in (301, 302, 303, 307, 308):
                redirect_count += 1
                if redirect_count > MAX_REDIRECTS:
                    return FetchResult(status="error", url=current_url, domain=cur_domain, reason="too_many_redirects", status_code=resp.status_code)
                loc = (resp.headers.get("Location") or "").strip()
                if not loc:
                    return FetchResult(status="error", url=current_url, domain=cur_domain, reason="missing_redirect_location", status_code=resp.status_code)
                current_url = urllib.parse.urljoin(current_url, loc)
                continue

            if resp.status_code == 429:
                return FetchResult(status="rate_limited", url=current_url, domain=cur_domain, reason="http_429", status_code=429)

            if resp.status_code in (401, 402, 403, 407, 451):
                return FetchResult(status="skipped", url=current_url, domain=cur_domain, reason=f"paywall_or_auth_http_{resp.status_code}", status_code=resp.status_code)

            if resp.status_code >= 400:
                return FetchResult(status="error", url=current_url, domain=cur_domain, reason=f"http_{resp.status_code}", status_code=resp.status_code)

            content_type = resp.headers.get("Content-Type", "text/html")
            if not any(ok_ct in content_type.lower() for ok_ct in ("text/", "application/xhtml", "application/xml", "application/json")):
                return FetchResult(status="skipped", url=current_url, domain=cur_domain, reason=f"unsupported_content_type:{content_type[:40]}", status_code=resp.status_code)

            try:
                content_len_hdr = resp.headers.get("Content-Length")
                if content_len_hdr and int(content_len_hdr) > self.config.fetch_max_bytes:
                    return FetchResult(status="skipped", url=current_url, domain=cur_domain, reason="exceeds_2mb_cap", status_code=resp.status_code)
            except (TypeError, ValueError):
                pass

            chunks: List[bytes] = []
            total_bytes = 0
            exceeded = False
            try:
                if hasattr(resp, "iter_content"):
                    for chunk in resp.iter_content(chunk_size=16384):
                        if not chunk:
                            continue
                        total_bytes += len(chunk)
                        if total_bytes > self.config.fetch_max_bytes:
                            exceeded = True
                            break
                        chunks.append(chunk)
                else:
                    raw_b = getattr(resp, "content", b"") or (getattr(resp, "text", "") or "").encode("utf-8")
                    if len(raw_b) > self.config.fetch_max_bytes:
                        exceeded = True
                    else:
                        chunks.append(raw_b)
                        total_bytes = len(raw_b)
            except Exception as exc:
                return FetchResult(status="error", url=current_url, domain=cur_domain, reason=f"stream_read_error:{type(exc).__name__}")

            if exceeded:
                return FetchResult(status="skipped", url=current_url, domain=cur_domain, reason="exceeds_2mb_cap", status_code=resp.status_code)

            body_bytes = b"".join(chunks)
            raw_preview = _decode_bytes(body_bytes[:16384], content_type)
            title, extracted = extract_main_text(body_bytes, content_type, url=current_url)

            paywalled, pw_reason = is_paywall_or_login_page(current_url, raw_preview, extracted)
            if paywalled:
                return FetchResult(status="skipped", url=current_url, domain=cur_domain, reason=pw_reason, status_code=resp.status_code)

            if len(extracted.strip()) < 80:
                return FetchResult(status="skipped", url=current_url, domain=cur_domain, reason="insufficient_text", status_code=resp.status_code)

            return FetchResult(
                status="ok",
                url=current_url,
                domain=cur_domain,
                title=title or cur_domain,
                text=extracted,
                content_bytes=total_bytes,
                status_code=resp.status_code,
            )

        return FetchResult(status="error", url=current_url, domain=domain, reason="too_many_redirects")
