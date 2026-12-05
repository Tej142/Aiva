"""Discovery Mode orchestrator, background idle-aware worker, budgets, circuit breaker, and nightly cleanup."""

import asyncio
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from core.discovery.config import DiscoveryConfig
from core.discovery.extractor import KnowledgeExtractor
from core.discovery.planner import TopicPlanner
from core.discovery.quality_gate import QualityGate
from core.discovery.safe_fetch import FetchResult, SafeFetcher
from core.discovery.search_adapters import SearchManager, SearchResult
from core.discovery.store import DiscoveryStore
from core.shared.logger import get_logger

logger = get_logger("DiscoveryWorker")


class _DryRunCancelled(Exception):
    pass


class _WorkerCancelled(Exception):
    pass


class DiscoveryPipeline:
    """Executes one search -> fetch -> extract -> gate/safety -> (optional) save cycle for a topic."""

    def __init__(
        self,
        store: DiscoveryStore,
        *,
        llm_gateway: Any = None,
        config: Optional[DiscoveryConfig] = None,
        search_manager: Optional[SearchManager] = None,
        fetcher: Optional[SafeFetcher] = None,
        extractor: Optional[KnowledgeExtractor] = None,
        planner: Optional[TopicPlanner] = None,
        quality_gate: Optional[QualityGate] = None,
        embedding_provider: Any = None,
    ):
        self.store = store
        self.config = config or DiscoveryConfig.from_env()
        self.search_manager = search_manager or SearchManager(self.config)
        self.fetcher = fetcher or SafeFetcher(self.config)
        self.extractor = extractor or KnowledgeExtractor(llm_gateway)
        self.planner = planner or TopicPlanner(store)
        self.quality_gate = quality_gate or QualityGate(store, self.config)
        self.embedding_provider = embedding_provider

    def _compute_embedding_bytes(self, text: str) -> Optional[bytes]:
        if self.embedding_provider is None:
            return None
        try:
            vec = self.embedding_provider.get_embedding_sync(text, timeout_s=1.0)
            if vec is not None:
                import numpy as np

                return np.asarray(vec, dtype=np.float32).tobytes()
        except Exception:
            pass
        return None

    async def run_once(
        self,
        user_id: str,
        *,
        topic: Optional[str] = None,
        dry_run: bool = False,
        trigger: str = "background",
        should_abort: Optional[Callable[[], bool]] = None,
        max_pages_per_run: int = 4,
    ) -> Dict[str, Any]:
        """Run a single Discovery cycle for `user_id` strictly within daily budgets.

        When `dry_run=True`, performs zero SQLite writes and returns would-save candidates.
        """
        cfg = self.config
        if not dry_run:
            usage = self.store.get_daily_usage(user_id)
            if usage["budget_exhausted"]:
                run_row = self.store.start_run(user_id)
                finished = self.store.finish_run(
                    run_row["id"],
                    user_id,
                    status="skipped_budget",
                    error="Daily Discovery quota reached",
                )
                return {
                    "run": finished,
                    "status": "skipped_budget",
                    "topic": None,
                    "saved_items": [],
                    "would_save": [],
                    "rejected": [],
                    "rate_limited": False,
                }
        else:
            usage = {
                "searches_used": 0,
                "searches_limit": cfg.daily_max_searches,
                "pages_used": 0,
                "pages_limit": cfg.daily_max_pages,
                "llm_calls_used": 0,
                "llm_calls_limit": cfg.daily_max_llm_calls,
                "storage_bytes": 0,
                "storage_limit_bytes": cfg.max_storage_mb * 1024 * 1024,
                "budget_exhausted": False,
            }

        planned = self.planner.select_next_topic(user_id, explicit_topic=topic) if not dry_run else {
            "id": None,
            "user_id": user_id,
            "topic": topic or "voice-assistant conversation design best practices",
            "safe_query": topic or "voice-assistant conversation design best practices",
            "origin": "user",
            "priority": 100,
        }
        if not planned:
            return {
                "run": None,
                "status": "no_topics",
                "topic": None,
                "saved_items": [],
                "would_save": [],
                "rejected": [],
                "rate_limited": False,
            }

        run_row = None if dry_run else self.store.start_run(user_id)
        searches = 0
        pages = 0
        llm_calls = 0
        items_saved = 0
        rate_limited = False
        saved_items: List[Dict[str, Any]] = []
        would_save: List[Dict[str, Any]] = []
        rejected_all: List[Dict[str, Any]] = []
        err_msg = ""

        def _check_abort() -> None:
            if should_abort and should_abort():
                raise _WorkerCancelled("Discovery run cancelled/paused cleanly")

        def _remaining_searches() -> int:
            return max(0, usage["searches_limit"] - (usage["searches_used"] + searches))

        def _remaining_pages() -> int:
            return max(0, usage["pages_limit"] - (usage["pages_used"] + pages))

        def _remaining_llm() -> int:
            return max(0, usage["llm_calls_limit"] - (usage["llm_calls_used"] + llm_calls))

        try:
            _check_abort()
            if _remaining_searches() <= 0:
                if run_row:
                    finished = self.store.finish_run(
                        run_row["id"],
                        user_id,
                        status="skipped_budget",
                        error="Daily search quota exhausted",
                    )
                    return {
                        "run": finished,
                        "status": "skipped_budget",
                        "topic": planned["topic"],
                        "saved_items": [],
                        "would_save": [],
                        "rejected": [],
                        "rate_limited": False,
                    }

            search_query = planned["safe_query"]
            search_out = await asyncio.to_thread(
                self.search_manager.search_all,
                search_query,
                limit_per_source=2,
                max_total=min(max_pages_per_run * 2, 10),
            )
            searches += int(search_out.get("searches_executed", 0))
            if search_out.get("rate_limited"):
                rate_limited = True
            if run_row:
                self.store.update_run_progress(run_row["id"], user_id, searches=searches)

            search_results: List[SearchResult] = list(search_out.get("results") or [])
            for sr in search_results[:max_pages_per_run]:
                _check_abort()
                if _remaining_pages() <= 0 or _remaining_llm() <= 0:
                    err_msg = "Daily page or LLM quota reached mid-run"
                    break

                fetch_res: FetchResult = await asyncio.to_thread(self.fetcher.fetch, sr.url)
                pages += 1
                if run_row:
                    self.store.update_run_progress(run_row["id"], user_id, pages=pages)

                if fetch_res.status == "rate_limited":
                    rate_limited = True
                    err_msg = "Upstream returned HTTP 429 during fetch"
                    break
                if fetch_res.status != "ok" or not fetch_res.text:
                    continue

                _check_abort()
                if _remaining_llm() <= 0:
                    err_msg = "Daily LLM call quota exhausted"
                    break

                ext_res = await self.extractor.extract_from_page(
                    topic=search_query,
                    source_url=fetch_res.url,
                    page_title=fetch_res.title or sr.title,
                    page_text=fetch_res.text,
                )
                llm_calls += int(ext_res.get("llm_calls", 0))
                if run_row:
                    self.store.update_run_progress(run_row["id"], user_id, llm_calls=llm_calls)

                if ext_res.get("rate_limited"):
                    rate_limited = True
                    err_msg = "LLM provider returned rate limit / quota error"
                    break

                candidates = ext_res.get("items") or []
                if dry_run:
                    from core.discovery.quality_gate import QualityGate

                    # Perform pure in-memory quality gate when dry-run requested for synthetic user
                    gate_res = self.quality_gate.evaluate_candidates(
                        user_id,
                        candidates,
                        raw_page_text=fetch_res.text,
                    ) if self._user_exists(user_id) else QualityGate(self.store, cfg).evaluate_candidates(
                        "__dry_run_ephemeral__",
                        candidates,
                        raw_page_text=fetch_res.text,
                    )
                else:
                    gate_res = self.quality_gate.evaluate_candidates(
                        user_id,
                        candidates,
                        raw_page_text=fetch_res.text,
                    )

                rejected_all.extend(gate_res.get("rejected") or [])
                for acc in gate_res.get("accepted") or []:
                    if dry_run:
                        would_save.append(acc)
                        continue
                    cur_storage = self.store.get_storage_bytes(user_id)
                    est_new = len(acc["title"]) + len(acc["summary"]) + len(acc["rule"]) + len(acc["source_url"])
                    if cur_storage + est_new > usage["storage_limit_bytes"]:
                        err_msg = "User Discovery storage limit reached"
                        break
                    emb_bytes = await asyncio.to_thread(
                        self._compute_embedding_bytes,
                        f"{acc['title']} {acc['summary']} {acc['rule']}",
                    )
                    saved = self.store.save_item(
                        user_id,
                        kind=acc["kind"],
                        title=acc["title"],
                        summary=acc["summary"],
                        rule=acc["rule"],
                        source_url=acc["source_url"],
                        source_domain=acc["source_domain"],
                        confidence=acc["confidence"],
                        status=acc["status"],
                        content_hash=acc["content_hash"],
                        expires_at=acc["expires_at"],
                        embedding=emb_bytes,
                    )
                    saved_items.append(saved)
                    items_saved += 1
                    if run_row:
                        self.store.update_run_progress(run_row["id"], user_id, items_saved=items_saved)

            if not dry_run and planned.get("id"):
                self.store.mark_topic_run(user_id, planned["id"])

            final_status = "failed" if (rate_limited and items_saved == 0) else "completed"
            if err_msg and "quota" in err_msg.lower() and items_saved == 0:
                final_status = "skipped_budget"

            finished = (
                self.store.finish_run(
                    run_row["id"],
                    user_id,
                    status=final_status,
                    searches=searches,
                    pages=pages,
                    llm_calls=llm_calls,
                    items_saved=items_saved,
                    error=err_msg,
                )
                if run_row
                else None
            )
            return {
                "run": finished,
                "status": final_status,
                "topic": planned["topic"],
                "searches": searches,
                "pages": pages,
                "llm_calls": llm_calls,
                "items_saved": items_saved,
                "saved_items": saved_items,
                "would_save": would_save if dry_run else saved_items,
                "rejected": rejected_all,
                "rate_limited": rate_limited,
                "error": err_msg,
            }

        except (asyncio.CancelledError, _WorkerCancelled) as cancel_exc:
            finished = (
                self.store.finish_run(
                    run_row["id"],
                    user_id,
                    status="stopped",
                    searches=searches,
                    pages=pages,
                    llm_calls=llm_calls,
                    items_saved=items_saved,
                    error=str(cancel_exc) or "Cancelled immediately",
                )
                if run_row
                else None
            )
            return {
                "run": finished,
                "status": "stopped",
                "topic": planned["topic"] if planned else None,
                "saved_items": saved_items,
                "would_save": would_save,
                "rejected": rejected_all,
                "rate_limited": rate_limited,
                "error": str(cancel_exc),
            }
        except Exception as exc:
            err_s = f"{type(exc).__name__}: {exc}"
            logger.warning(f"[DiscoveryPipeline] Run failed: {err_s}")
            finished = (
                self.store.finish_run(
                    run_row["id"],
                    user_id,
                    status="failed",
                    searches=searches,
                    pages=pages,
                    llm_calls=llm_calls,
                    items_saved=items_saved,
                    error=err_s,
                )
                if run_row
                else None
            )
            return {
                "run": finished,
                "status": "failed",
                "topic": planned["topic"] if planned else None,
                "saved_items": saved_items,
                "would_save": would_save,
                "rejected": rejected_all,
                "rate_limited": rate_limited,
                "error": err_s,
            }

    def _user_exists(self, user_id: str) -> bool:
        try:
            return self.store.db.get_user_by_id(user_id) is not None
        except Exception:
            return False


class DiscoveryScheduler:
    """Idle-aware background worker scheduling enabled users with backoff, circuit breaker, and nightly cleanup."""

    def __init__(
        self,
        store: DiscoveryStore,
        pipeline: DiscoveryPipeline,
        *,
        config: Optional[DiscoveryConfig] = None,
        clock_fn: Optional[Callable[[], float]] = None,
    ):
        self.store = store
        self.pipeline = pipeline
        self.config = config or pipeline.config or DiscoveryConfig.from_env()
        self._clock = clock_fn or time.time
        self._running = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._main_task: Optional[asyncio.Task] = None

        self._lock = threading.RLock()
        self._active_interactive_turns = 0
        self._last_interactive_at = self._clock()
        self._active_tasks: Dict[str, asyncio.Task] = {}
        self._stop_events: Dict[str, threading.Event] = {}

        # Circuit breaker & backoff state per user_id
        self._consecutive_failures: Dict[str, int] = {}
        self._backoff_until: Dict[str, float] = {}
        self._last_cleanup_at: float = 0.0

    def note_interactive_activity(self) -> None:
        with self._lock:
            self._last_interactive_at = self._clock()

    def begin_interactive_turn(self) -> None:
        with self._lock:
            self._active_interactive_turns += 1
            self._last_interactive_at = self._clock()
            events = list(self._stop_events.values())
        # Preempt any background-triggered discovery run so interactive requests stay fast
        for ev in events:
            ev.set()

    def end_interactive_turn(self) -> None:
        with self._lock:
            if self._active_interactive_turns > 0:
                self._active_interactive_turns -= 1
            self._last_interactive_at = self._clock()

    def is_idle(self) -> bool:
        with self._lock:
            if self._active_interactive_turns > 0:
                return False
            idle_s = DiscoveryConfig.from_env().idle_seconds if self.config is None else self.config.idle_seconds
            return (self._clock() - self._last_interactive_at) >= float(idle_s)

    def notify_user_enabled(self, user_id: str) -> None:
        with self._lock:
            ev = self._stop_events.get(user_id)
        if ev is not None:
            ev.clear()

    def stop_user_run(self, user_id: str) -> bool:
        """Immediately stop any in-flight Discovery task when toggle is turned OFF (thread-safe)."""
        with self._lock:
            ev = self._stop_events.setdefault(user_id, threading.Event())
            ev.set()
            task = self._active_tasks.get(user_id)
            loop = self._loop
        if task is not None and not task.done():
            try:
                running_loop = asyncio.get_running_loop()
            except RuntimeError:
                running_loop = None
            if loop is not None and loop.is_running() and running_loop is not loop:
                loop.call_soon_threadsafe(task.cancel)
            else:
                task.cancel()
            return True
        return False

    def get_user_runtime_state(self, user_id: str) -> Dict[str, Any]:
        now = self._clock()
        until = self._backoff_until.get(user_id, 0.0)
        fails = self._consecutive_failures.get(user_id, 0)
        task = self._active_tasks.get(user_id)
        return {
            "worker_running": bool(task is not None and not task.done()),
            "circuit_open": now < until and fails >= self.config.circuit_breaker_threshold,
            "backoff_until": until if now < until else None,
            "circuit_open_until": until if (now < until and fails >= self.config.circuit_breaker_threshold) else None,
            "consecutive_failures": fails,
            "is_idle": self.is_idle(),
        }

    def start(self, loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
        if self._running:
            return
        self._running = True
        target_loop = loop
        if target_loop is None:
            try:
                target_loop = asyncio.get_running_loop()
            except RuntimeError:
                return
        self._loop = target_loop
        self._main_task = target_loop.create_task(self._loop_worker())

    def stop(self) -> None:
        self._running = False
        for uid in list(self._active_tasks.keys()):
            self.stop_user_run(uid)
        if self._main_task and not self._main_task.done():
            self._main_task.cancel()

    def _record_outcome(self, user_id: str, res: Dict[str, Any]) -> None:
        status = res.get("status")
        rate_limited = bool(res.get("rate_limited"))
        if status == "completed" and not rate_limited:
            self._consecutive_failures[user_id] = 0
            self._backoff_until.pop(user_id, None)
            return

        if rate_limited or status == "failed":
            fails = self._consecutive_failures.get(user_id, 0) + 1
            self._consecutive_failures[user_id] = fails
            now = self._clock()
            if fails >= self.config.circuit_breaker_threshold:
                self._backoff_until[user_id] = now + float(self.config.circuit_breaker_cooldown_s)
                logger.warning(
                    f"[DiscoveryScheduler] Circuit breaker opened for user={user_id[:8]} "
                    f"for {self.config.circuit_breaker_cooldown_s}s after {fails} failures"
                )
            else:
                backoff_s = min(float(self.config.circuit_breaker_cooldown_s), 60.0 * (2 ** (fails - 1)))
                self._backoff_until[user_id] = now + backoff_s
                logger.warning(
                    f"[DiscoveryScheduler] Backoff {backoff_s:.0f}s for user={user_id[:8]} (fails={fails})"
                )

    async def trigger_manual_run(self, user_id: str, topic: Optional[str] = None) -> Dict[str, Any]:
        """Run one immediate discovery cycle on explicit user request."""
        if not self.store.get_settings(user_id)["enabled"]:
            raise ValueError("Discovery Mode is OFF. Turn Discovery Mode ON before running.")
        return await self._execute_for_user(user_id, topic=topic, trigger="manual")

    async def _execute_for_user(
        self,
        user_id: str,
        *,
        topic: Optional[str] = None,
        trigger: str = "background",
    ) -> Dict[str, Any]:
        stop_ev = threading.Event()
        with self._lock:
            self._stop_events[user_id] = stop_ev
            try:
                self._loop = asyncio.get_running_loop()
            except RuntimeError:
                pass

        def _should_abort() -> bool:
            if stop_ev.is_set():
                return True
            if not self.store.get_settings(user_id)["enabled"]:
                return True
            if trigger == "background":
                with self._lock:
                    if self._active_interactive_turns > 0:
                        return True
            return False

        async def _runner():
            return await self.pipeline.run_once(
                user_id,
                topic=topic,
                dry_run=False,
                trigger=trigger,
                should_abort=_should_abort,
            )

        task = asyncio.create_task(_runner())
        with self._lock:
            self._active_tasks[user_id] = task
        try:
            res = await task
        except asyncio.CancelledError:
            res = {"status": "stopped", "error": "Worker stopped immediately", "saved_items": [], "rate_limited": False}
        finally:
            with self._lock:
                if self._active_tasks.get(user_id) is task:
                    self._active_tasks.pop(user_id, None)
        self._record_outcome(user_id, res)
        return res

    async def run_cleanup(self, now: Optional[float] = None) -> Dict[str, int]:
        ts = float(now if now is not None else self._clock())
        res = self.store.cleanup_expired_and_unused(
            archive_unused_days=self.config.archive_unused_days,
            now=ts,
        )
        self._last_cleanup_at = ts
        return res

    async def tick_once(self) -> Dict[str, Any]:
        """Single scheduler tick (also callable directly from deterministic unit tests)."""
        now = self._clock()
        if (now - self._last_cleanup_at) >= 86400.0:
            await self.run_cleanup(now=now)

        if not self.is_idle():
            return {"action": "skipped_busy", "ran": []}

        ran: List[Dict[str, Any]] = []
        for uid in self.store.list_enabled_user_ids():
            if not self.is_idle():
                break
            if now < self._backoff_until.get(uid, 0.0):
                continue
            existing_task = self._active_tasks.get(uid)
            if existing_task is not None and not existing_task.done():
                continue
            res = await self._execute_for_user(uid, trigger="background")
            ran.append({"user_id": uid, "status": res.get("status")})
        return {"action": "tick", "ran": ran}

    async def _loop_worker(self) -> None:
        while self._running:
            try:
                await self.tick_once()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning(f"[DiscoveryScheduler] Tick warning: {type(exc).__name__}")
            try:
                await asyncio.sleep(float(self.config.tick_seconds))
            except asyncio.CancelledError:
                break
