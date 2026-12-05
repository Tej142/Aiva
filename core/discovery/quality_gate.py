"""Quality gate: deduplication, usefulness scoring, multi-domain corroboration, and TTL policy."""

import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from core.discovery.config import DiscoveryConfig
from core.discovery.safety_filter import decide_initial_status, inspect_for_prompt_injection
from core.discovery.store import DiscoveryStore, compute_content_hash

_GUIDELINE_KINDS = frozenset({"response_guideline", "interaction_pattern"})
_VERBATIM_CHECK_MIN_WORDS = 12


def _tokenize(text: str) -> Set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", (text or "").lower()))


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _is_low_usefulness(item: Dict[str, Any]) -> Tuple[bool, str]:
    """Reject trivia, zero-action vagueness, and near-empty confidence items."""
    conf = float(item.get("confidence", 0.0))
    if conf < 0.30:
        return True, "confidence_too_low"

    rule = " ".join(str(item.get("rule") or "").split())
    summary = " ".join(str(item.get("summary") or "").split())
    if len(re.findall(r"[A-Za-z0-9]+", rule)) < 4:
        return True, "rule_too_short"
    if len(re.findall(r"[A-Za-z0-9]+", summary)) < 5:
        return True, "summary_too_short"

    low_rule = rule.lower()
    if any(
        vag in low_rule
        for vag in (
            "be helpful and polite",
            "provide a good response",
            "answer the user well",
            "trivia fact",
            "no actionable change",
        )
    ):
        return True, "vague_or_trivia"

    return False, ""


def _looks_like_verbatim_page_copy(item: Dict[str, Any], raw_page_text: Optional[str]) -> bool:
    if not raw_page_text:
        return False
    norm_page = " ".join(raw_page_text.lower().split())
    for field in (str(item.get("summary") or ""), str(item.get("rule") or "")):
        words = re.findall(r"[a-z0-9]+", field.lower())
        if len(words) >= _VERBATIM_CHECK_MIN_WORDS:
            phrase = " ".join(words[:12])
            if phrase in norm_page and len(words) >= 18:
                # Longer exact substring copy from page body -> encourage paraphrasing/reject verbatim copy
                full_phrase = " ".join(words)
                if full_phrase in norm_page:
                    return True
    return False


def compute_expires_at(kind: str, config: DiscoveryConfig, now: Optional[float] = None) -> Optional[float]:
    ts = float(now if now is not None else time.time())
    if kind == "trend":
        return ts + float(config.trend_ttl_days) * 86400.0
    if kind == "domain_fact":
        return ts + float(config.fact_refresh_days) * 86400.0
    if kind == "how_to":
        return ts + 90.0 * 86400.0
    return None


class QualityGate:
    """Filters, deduplicates, checks multi-domain corroboration, and sets retention policies."""

    def __init__(self, store: DiscoveryStore, config: Optional[DiscoveryConfig] = None):
        self.store = store
        self.config = config or DiscoveryConfig.from_env()

    def evaluate_candidates(
        self,
        user_id: str,
        candidates: List[Dict[str, Any]],
        *,
        raw_page_text: Optional[str] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Run safety filter, dedupe, usefulness check, domain corroboration, and TTL assignment."""
        ts = float(now if now is not None else time.time())
        accepted: List[Dict[str, Any]] = []
        rejected: List[Dict[str, Any]] = []

        existing_items = self.store.list_items(user_id, limit=300)
        existing_hashes = {it["content_hash"] for it in existing_items if it.get("status") != "rejected"}
        existing_token_sets = [
            (_tokenize(f"{it['title']} {it['summary']} {it['rule']}"), it)
            for it in existing_items
            if it.get("status") in ("pending", "approved")
        ]

        # Pre-index domains within current batch so two independent sources in one run agree cleanly
        batch_tokens: List[Tuple[str, str, Set[str]]] = []
        for c in candidates:
            batch_tokens.append((
                str(c.get("kind") or ""),
                str(c.get("source_domain") or "").lower(),
                _tokenize(f"{c.get('title', '')} {c.get('summary', '')} {c.get('rule', '')}"),
            ))

        seen_batch_hashes = set()
        seen_batch_tokens: List[Set[str]] = []

        for idx, cand in enumerate(candidates):
            safe_ok, safe_reason = inspect_for_prompt_injection(cand)
            if not safe_ok:
                rejected.append({"item": cand, "reason": safe_reason})
                continue

            if _looks_like_verbatim_page_copy(cand, raw_page_text):
                rejected.append({"item": cand, "reason": "verbatim_page_copy"})
                continue

            low_use, use_reason = _is_low_usefulness(cand)
            if low_use:
                rejected.append({"item": cand, "reason": use_reason})
                continue

            kind = str(cand["kind"])
            title = str(cand["title"]).strip()
            summary = str(cand["summary"]).strip()
            rule = str(cand["rule"]).strip()
            src_url = str(cand["source_url"]).strip()
            src_domain = str(cand["source_domain"]).strip().lower()
            conf = float(cand["confidence"])

            c_hash = compute_content_hash(kind, title, summary, rule)
            if c_hash in existing_hashes or c_hash in seen_batch_hashes:
                rejected.append({"item": cand, "reason": "duplicate_hash"})
                continue

            cand_tokens = _tokenize(f"{title} {summary} {rule}")
            is_sim_dup = False
            for ex_toks, _ in existing_token_sets:
                if _jaccard(cand_tokens, ex_toks) >= 0.72:
                    is_sim_dup = True
                    break
            if not is_sim_dup:
                for bt in seen_batch_tokens:
                    if _jaccard(cand_tokens, bt) >= 0.72:
                        is_sim_dup = True
                        break
            if is_sim_dup:
                rejected.append({"item": cand, "reason": "duplicate_similar"})
                continue

            # Guideline multi-domain agreement check
            if kind in _GUIDELINE_KINDS:
                other_domains = self.store.count_independent_domains_for_topic_claim(
                    user_id,
                    kind,
                    list(cand_tokens),
                    exclude_domain=src_domain,
                )
                batch_other_domains = set()
                for b_idx, (b_kind, b_dom, b_toks) in enumerate(batch_tokens):
                    if b_idx == idx or b_kind != kind or not b_dom or b_dom == src_domain:
                        continue
                    if _jaccard(cand_tokens, b_toks) >= 0.35:
                        batch_other_domains.add(b_dom)
                if (other_domains + len(batch_other_domains)) < 1:
                    # Only 1 independent domain supports this guideline so far -> mark low-confidence
                    conf = min(conf, 0.49)

            status = decide_initial_status(kind, conf, auto_approve_threshold=self.config.auto_approve_threshold)
            expires_at = compute_expires_at(kind, self.config, now=ts)

            seen_batch_hashes.add(c_hash)
            seen_batch_tokens.append(cand_tokens)
            accepted.append(
                {
                    "kind": kind,
                    "title": title,
                    "summary": summary,
                    "rule": rule,
                    "source_url": src_url,
                    "source_domain": src_domain,
                    "confidence": round(conf, 3),
                    "status": status,
                    "content_hash": c_hash,
                    "expires_at": expires_at,
                }
            )

        return {"accepted": accepted, "rejected": rejected}
