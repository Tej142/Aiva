"""SQLite persistence and FTS5 indexing for AIVA Discovery Mode, strictly isolated per user."""

from datetime import datetime, timezone
import hashlib
import json
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid

from core.discovery.config import DiscoveryConfig
from core.memory.store import _build_fts_query
from core.shared.logger import get_logger

logger = get_logger("DiscoveryStore")

VALID_TOPIC_ORIGINS = frozenset({"builtin", "usage_gap", "user"})
VALID_TOPIC_STATUSES = frozenset({"active", "paused"})
VALID_ITEM_KINDS = frozenset({
    "interaction_pattern",
    "response_guideline",
    "how_to",
    "domain_fact",
    "trend",
})
VALID_ITEM_STATUSES = frozenset({"pending", "approved", "rejected", "expired", "archived"})
VALID_RUN_STATUSES = frozenset({"running", "completed", "failed", "stopped", "skipped_budget"})

BUILTIN_SEED_TOPICS: Tuple[Tuple[str, int], ...] = (
    ("voice-assistant conversation design best practices", 90),
    ("voice command phrasing and natural disambiguation", 85),
    ("AI assistant response tone brevity confirmation UX", 80),
    ("Windows desktop automation power user tips PowerShell WinUI", 75),
    ("practical productivity shortcuts and assistant workflows", 70),
)


def compute_content_hash(kind: str, title: str, summary: str, rule: str = "") -> str:
    """Stable normalized SHA-256 hash for dedupe across sources."""
    norm = " ".join(f"{kind}|{title}|{summary}|{rule}".lower().split())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _day_start_epoch(now: Optional[float] = None) -> float:
    ts = float(now if now is not None else time.time())
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    midnight = datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc)
    return midnight.timestamp()


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _normalize_topic(topic: str) -> str:
    clean = " ".join(str(topic or "").split()).strip()
    clean = re.sub(r"[\r\n\t<>]", " ", clean)
    return clean[:160].strip()


class DiscoveryStore:
    """Thread-safe SQLite store for Discovery settings, topics, runs, and knowledge items."""

    def __init__(self, db):
        self.db = db
        self._lock = threading.RLock()
        self.ensure_schema()

    def _conn(self) -> sqlite3.Connection:
        return self.db.get_connection()

    def ensure_schema(self) -> None:
        with self._lock:
            conn = self._conn()
            cur = conn.cursor()

            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS discovery_settings (
                    user_id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    budgets_json TEXT NOT NULL DEFAULT '{}',
                    updated_at REAL NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS discovery_topics (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    origin TEXT NOT NULL DEFAULT 'user',
                    priority INTEGER NOT NULL DEFAULT 50,
                    last_run_at REAL,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at REAL NOT NULL DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_discovery_topics_user_topic
                    ON discovery_topics(user_id, LOWER(topic));
                CREATE INDEX IF NOT EXISTS idx_discovery_topics_user_status
                    ON discovery_topics(user_id, status, priority DESC);

                CREATE TABLE IF NOT EXISTS discovery_runs (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    ended_at REAL,
                    searches INTEGER NOT NULL DEFAULT 0,
                    pages INTEGER NOT NULL DEFAULT 0,
                    llm_calls INTEGER NOT NULL DEFAULT 0,
                    items_saved INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'running',
                    error TEXT DEFAULT '',
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_discovery_runs_user_started
                    ON discovery_runs(user_id, started_at DESC);

                CREATE TABLE IF NOT EXISTS knowledge_items (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'user',
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    rule TEXT NOT NULL DEFAULT '',
                    source_url TEXT NOT NULL,
                    source_domain TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 0.5,
                    status TEXT NOT NULL DEFAULT 'pending',
                    content_hash TEXT NOT NULL,
                    embedding BLOB DEFAULT NULL,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    expires_at REAL,
                    last_used_at REAL,
                    use_count INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_knowledge_user_status
                    ON knowledge_items(user_id, status, pinned DESC, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_knowledge_user_kind
                    ON knowledge_items(user_id, kind, status);
                CREATE INDEX IF NOT EXISTS idx_knowledge_user_hash
                    ON knowledge_items(user_id, content_hash);
                CREATE INDEX IF NOT EXISTS idx_knowledge_expires
                    ON knowledge_items(expires_at);

                CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_items_fts USING fts5(
                    item_id UNINDEXED,
                    user_id UNINDEXED,
                    title,
                    summary,
                    rule,
                    source_domain
                );
                """
            )
            cols = {r["name"] for r in cur.execute("PRAGMA table_info(knowledge_items)").fetchall()}
            if "pinned" not in cols:
                cur.execute("ALTER TABLE knowledge_items ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
            t_cols = {r["name"] for r in cur.execute("PRAGMA table_info(discovery_topics)").fetchall()}
            if "created_at" not in t_cols:
                cur.execute("ALTER TABLE discovery_topics ADD COLUMN created_at REAL NOT NULL DEFAULT 0")
            conn.commit()

    # ------------------------------------------------------------------
    # SETTINGS & INITIALIZATION
    # ------------------------------------------------------------------

    def _effective_budgets(self, stored_json: Optional[str]) -> Dict[str, int]:
        cfg = DiscoveryConfig.from_env()
        defaults = cfg.default_budgets_dict()
        parsed = _safe_json_loads(stored_json, {})
        if not isinstance(parsed, dict):
            return defaults
        out = dict(defaults)
        for key in ("max_searches", "max_pages", "max_llm_calls", "max_storage_mb"):
            if key in parsed and isinstance(parsed[key], (int, float)) and parsed[key] > 0:
                out[key] = int(parsed[key])
        return out

    def ensure_user_initialized(self, user_id: str, seed_builtins: bool = True) -> Dict[str, Any]:
        """Ensure per-user settings row exists and builtin seed topics are populated once."""
        if not user_id:
            raise ValueError("user_id is required")
        with self._lock:
            conn = self._conn()
            now = time.time()
            row = conn.execute(
                "SELECT user_id, enabled, budgets_json, updated_at FROM discovery_settings WHERE user_id = ?",
                (user_id,),
            ).fetchone()

            if row is None:
                cfg = DiscoveryConfig.from_env()
                budgets = cfg.default_budgets_dict()
                budgets_store = {**budgets, "_builtin_seeded": bool(seed_builtins)}
                enabled = 1 if cfg.enabled_default else 0
                conn.execute(
                    """
                    INSERT INTO discovery_settings (user_id, enabled, budgets_json, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, enabled, json.dumps(budgets_store), now),
                )
                if seed_builtins:
                    for topic_text, prio in BUILTIN_SEED_TOPICS:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO discovery_topics
                                (id, user_id, topic, origin, priority, last_run_at, status, created_at)
                            VALUES (?, ?, ?, 'builtin', ?, NULL, 'active', ?)
                            """,
                            (f"dtop_{uuid.uuid4().hex[:12]}", user_id, topic_text, prio, now),
                        )
                conn.commit()
                return {
                    "user_id": user_id,
                    "enabled": bool(enabled),
                    "budgets": budgets,
                    "updated_at": now,
                }

            budgets_raw = _safe_json_loads(row["budgets_json"], {})
            if seed_builtins and not (isinstance(budgets_raw, dict) and budgets_raw.get("_builtin_seeded")):
                for topic_text, prio in BUILTIN_SEED_TOPICS:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO discovery_topics
                            (id, user_id, topic, origin, priority, last_run_at, status, created_at)
                        VALUES (?, ?, ?, 'builtin', ?, NULL, 'active', ?)
                        """,
                        (f"dtop_{uuid.uuid4().hex[:12]}", user_id, topic_text, prio, now),
                    )
                merged = dict(budgets_raw) if isinstance(budgets_raw, dict) else {}
                merged["_builtin_seeded"] = True
                conn.execute(
                    "UPDATE discovery_settings SET budgets_json = ?, updated_at = ? WHERE user_id = ?",
                    (json.dumps(merged), now, user_id),
                )
                conn.commit()

            return {
                "user_id": user_id,
                "enabled": bool(row["enabled"]),
                "budgets": self._effective_budgets(row["budgets_json"]),
                "updated_at": float(row["updated_at"]),
            }

    def get_settings(self, user_id: str) -> Dict[str, Any]:
        return self.ensure_user_initialized(user_id, seed_builtins=True)

    def set_enabled(
        self,
        user_id: str,
        enabled: Optional[bool] = None,
        budgets: Optional[Dict[str, int]] = None,
    ) -> Dict[str, Any]:
        current = self.ensure_user_initialized(user_id, seed_builtins=True)
        new_enabled = (not current["enabled"]) if enabled is None else bool(enabled)
        now = time.time()
        with self._lock:
            conn = self._conn()
            row = conn.execute(
                "SELECT budgets_json FROM discovery_settings WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            raw = _safe_json_loads(row["budgets_json"] if row else "{}", {})
            if not isinstance(raw, dict):
                raw = {}
            if budgets:
                for key in ("max_searches", "max_pages", "max_llm_calls", "max_storage_mb"):
                    if key in budgets and int(budgets[key]) > 0:
                        raw[key] = int(budgets[key])
            conn.execute(
                """
                UPDATE discovery_settings
                SET enabled = ?, budgets_json = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (1 if new_enabled else 0, json.dumps(raw), now, user_id),
            )
            conn.commit()
        return self.get_settings(user_id)

    def list_enabled_user_ids(self) -> List[str]:
        """Return user IDs that currently have Discovery Mode enabled and are active."""
        with self._lock:
            rows = self._conn().execute(
                """
                SELECT ds.user_id
                FROM discovery_settings ds
                JOIN users u ON u.id = ds.user_id
                WHERE ds.enabled = 1 AND u.is_active = 1 AND u.gate_state = 'active'
                ORDER BY ds.updated_at ASC
                """
            ).fetchall()
            return [str(r["user_id"]) for r in rows]

    # ------------------------------------------------------------------
    # TOPICS
    # ------------------------------------------------------------------

    def list_topics(self, user_id: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        self.ensure_user_initialized(user_id, seed_builtins=True)
        sql = """
            SELECT id, user_id, topic, origin, priority, last_run_at, status, created_at
            FROM discovery_topics
            WHERE user_id = ?
        """
        params: List[Any] = [user_id]
        if status and status in VALID_TOPIC_STATUSES:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY priority DESC, COALESCE(last_run_at, 0) ASC, created_at ASC"
        with self._lock:
            rows = self._conn().execute(sql, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def add_topic(
        self,
        user_id: str,
        topic: str,
        *,
        origin: str = "user",
        priority: int = 60,
    ) -> Tuple[Dict[str, Any], bool]:
        """Create a discovery topic for user_id. Returns (topic_dict, created_new)."""
        self.ensure_user_initialized(user_id, seed_builtins=True)
        clean_topic = _normalize_topic(topic)
        if len(clean_topic) < 2:
            raise ValueError("Topic must be at least 2 characters.")
        from core.memory.safety import contains_sensitive_data

        has_secret, secret_kind = contains_sensitive_data(clean_topic)
        if has_secret:
            raise ValueError(f"Topic rejected: contains sensitive data ({secret_kind}).")
        eff_origin = origin if origin in VALID_TOPIC_ORIGINS else "user"
        eff_prio = max(1, min(100, int(priority)))

        with self._lock:
            conn = self._conn()
            existing = conn.execute(
                """
                SELECT id, user_id, topic, origin, priority, last_run_at, status, created_at
                FROM discovery_topics
                WHERE user_id = ? AND LOWER(topic) = LOWER(?)
                LIMIT 1
                """,
                (user_id, clean_topic),
            ).fetchone()
            if existing:
                return dict(existing), False

            now = time.time()
            tid = f"dtop_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO discovery_topics
                    (id, user_id, topic, origin, priority, last_run_at, status, created_at)
                VALUES (?, ?, ?, ?, ?, NULL, 'active', ?)
                """,
                (tid, user_id, clean_topic, eff_origin, eff_prio, now),
            )
            conn.commit()
            row = conn.execute(
                "SELECT id, user_id, topic, origin, priority, last_run_at, status, created_at FROM discovery_topics WHERE id = ?",
                (tid,),
            ).fetchone()
            return dict(row), True

    def mark_topic_run(self, user_id: str, topic_id: str, now: Optional[float] = None) -> None:
        ts = float(now if now is not None else time.time())
        with self._lock:
            conn = self._conn()
            conn.execute(
                "UPDATE discovery_topics SET last_run_at = ? WHERE id = ? AND user_id = ?",
                (ts, topic_id, user_id),
            )
            conn.commit()

    def delete_topic(self, user_id: str, topic_id: str) -> bool:
        with self._lock:
            conn = self._conn()
            cur = conn.execute(
                "DELETE FROM discovery_topics WHERE id = ? AND user_id = ?",
                (topic_id, user_id),
            )
            conn.commit()
            return int(cur.rowcount or 0) > 0

    def next_due_topic(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Select highest-priority active topic ordered by staleness."""
        self.ensure_user_initialized(user_id, seed_builtins=True)
        with self._lock:
            row = self._conn().execute(
                """
                SELECT id, user_id, topic, origin, priority, last_run_at, status, created_at
                FROM discovery_topics
                WHERE user_id = ? AND status = 'active'
                ORDER BY COALESCE(last_run_at, 0) ASC, priority DESC, created_at ASC
                LIMIT 1
                """,
                (user_id,),
            ).fetchone()
            return dict(row) if row else None

    # ------------------------------------------------------------------
    # RUNS & QUOTAS
    # ------------------------------------------------------------------

    def start_run(self, user_id: str, started_at: Optional[float] = None) -> Dict[str, Any]:
        self.ensure_user_initialized(user_id, seed_builtins=True)
        ts = float(started_at if started_at is not None else time.time())
        rid = f"drun_{uuid.uuid4().hex[:12]}"
        with self._lock:
            conn = self._conn()
            conn.execute(
                """
                INSERT INTO discovery_runs
                    (id, user_id, started_at, ended_at, searches, pages, llm_calls, items_saved, status, error)
                VALUES (?, ?, ?, NULL, 0, 0, 0, 0, 'running', '')
                """,
                (rid, user_id, ts),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM discovery_runs WHERE id = ?", (rid,)).fetchone()
            return dict(row)

    def update_run_progress(
        self,
        run_id: str,
        user_id: str,
        *,
        searches: Optional[int] = None,
        pages: Optional[int] = None,
        llm_calls: Optional[int] = None,
        items_saved: Optional[int] = None,
    ) -> None:
        fields = []
        vals: List[Any] = []
        for col, val in (
            ("searches", searches),
            ("pages", pages),
            ("llm_calls", llm_calls),
            ("items_saved", items_saved),
        ):
            if val is not None:
                fields.append(f"{col} = ?")
                vals.append(max(0, int(val)))
        if not fields:
            return
        vals.extend([run_id, user_id])
        with self._lock:
            conn = self._conn()
            conn.execute(
                f"UPDATE discovery_runs SET {', '.join(fields)} WHERE id = ? AND user_id = ?",
                tuple(vals),
            )
            conn.commit()

    def finish_run(
        self,
        run_id: str,
        user_id: str,
        *,
        status: str = "completed",
        searches: int = 0,
        pages: int = 0,
        llm_calls: int = 0,
        items_saved: int = 0,
        error: str = "",
        ended_at: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        eff_status = status if status in VALID_RUN_STATUSES else "completed"
        ts = float(ended_at if ended_at is not None else time.time())
        with self._lock:
            conn = self._conn()
            conn.execute(
                """
                UPDATE discovery_runs
                SET ended_at = ?, searches = ?, pages = ?, llm_calls = ?, items_saved = ?, status = ?, error = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    ts,
                    max(0, int(searches)),
                    max(0, int(pages)),
                    max(0, int(llm_calls)),
                    max(0, int(items_saved)),
                    eff_status,
                    str(error or "")[:500],
                    run_id,
                    user_id,
                ),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM discovery_runs WHERE id = ? AND user_id = ?",
                (run_id, user_id),
            ).fetchone()
            return dict(row) if row else None

    def list_runs(self, user_id: str, limit: int = 30) -> List[Dict[str, Any]]:
        lim = max(1, min(100, int(limit)))
        with self._lock:
            rows = self._conn().execute(
                """
                SELECT * FROM discovery_runs
                WHERE user_id = ?
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (user_id, lim),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_storage_bytes(self, user_id: str) -> int:
        with self._lock:
            row = self._conn().execute(
                """
                SELECT COALESCE(SUM(
                    LENGTH(COALESCE(title, '')) +
                    LENGTH(COALESCE(summary, '')) +
                    LENGTH(COALESCE(rule, '')) +
                    LENGTH(COALESCE(source_url, '')) +
                    LENGTH(COALESCE(source_domain, '')) +
                    LENGTH(COALESCE(embedding, x''))
                ), 0) AS used_bytes
                FROM knowledge_items
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
            return int(row["used_bytes"] or 0) if row else 0

    def get_daily_usage(self, user_id: str, now: Optional[float] = None) -> Dict[str, Any]:
        settings = self.ensure_user_initialized(user_id, seed_builtins=True)
        budgets = settings["budgets"]
        day_start = _day_start_epoch(now)
        with self._lock:
            row = self._conn().execute(
                """
                SELECT
                    COALESCE(SUM(searches), 0) AS searches_used,
                    COALESCE(SUM(pages), 0) AS pages_used,
                    COALESCE(SUM(llm_calls), 0) AS llm_calls_used,
                    COALESCE(SUM(items_saved), 0) AS items_saved_today
                FROM discovery_runs
                WHERE user_id = ? AND started_at >= ?
                """,
                (user_id, day_start),
            ).fetchone()
            storage_bytes = self.get_storage_bytes(user_id)

        max_searches = int(budgets.get("max_searches", 100))
        max_pages = int(budgets.get("max_pages", 200))
        max_llm_calls = int(budgets.get("max_llm_calls", 150))
        max_storage_mb = int(budgets.get("max_storage_mb", 100))
        max_storage_bytes = max_storage_mb * 1024 * 1024

        searches_used = int(row["searches_used"] or 0) if row else 0
        pages_used = int(row["pages_used"] or 0) if row else 0
        llm_calls_used = int(row["llm_calls_used"] or 0) if row else 0
        items_saved_today = int(row["items_saved_today"] or 0) if row else 0

        return {
            "searches_used": searches_used,
            "searches_limit": max_searches,
            "pages_used": pages_used,
            "pages_limit": max_pages,
            "llm_calls_used": llm_calls_used,
            "llm_calls_limit": max_llm_calls,
            "items_saved_today": items_saved_today,
            "storage_bytes": storage_bytes,
            "storage_mb": round(storage_bytes / (1024 * 1024), 3),
            "storage_limit_mb": max_storage_mb,
            "storage_limit_bytes": max_storage_bytes,
            "budget_exhausted": (
                searches_used >= max_searches
                or pages_used >= max_pages
                or llm_calls_used >= max_llm_calls
                or storage_bytes >= max_storage_bytes
            ),
        }

    # ------------------------------------------------------------------
    # KNOWLEDGE ITEMS + FTS5
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["pinned"] = bool(d.get("pinned", 0))
        # Omit raw binary blob from JSON API dicts while keeping embedding metadata clear
        raw_emb = d.pop("embedding", None)
        d["has_embedding"] = raw_emb is not None and len(raw_emb) > 0
        return d

    def _sync_fts(self, conn: sqlite3.Connection, item_id: str, user_id: str, title: str, summary: str, rule: str, domain: str) -> None:
        conn.execute(
            "DELETE FROM knowledge_items_fts WHERE item_id = ? AND user_id = ?",
            (item_id, user_id),
        )
        conn.execute(
            """
            INSERT INTO knowledge_items_fts (item_id, user_id, title, summary, rule, source_domain)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item_id, user_id, title, summary, rule, domain),
        )

    def save_item(
        self,
        user_id: str,
        *,
        kind: str,
        title: str,
        summary: str,
        rule: str,
        source_url: str,
        source_domain: str,
        confidence: float,
        status: str = "pending",
        scope: str = "user",
        expires_at: Optional[float] = None,
        created_at: Optional[float] = None,
        content_hash: Optional[str] = None,
        pinned: bool = False,
        embedding: Optional[bytes] = None,
    ) -> Dict[str, Any]:
        if kind not in VALID_ITEM_KINDS:
            raise ValueError(f"Invalid knowledge item kind: {kind}")
        if status not in VALID_ITEM_STATUSES:
            raise ValueError(f"Invalid knowledge item status: {status}")
        now = float(created_at if created_at is not None else time.time())
        c_hash = content_hash or compute_content_hash(kind, title, summary, rule)
        kid = f"kno_{uuid.uuid4().hex[:12]}"
        eff_conf = max(0.0, min(1.0, float(confidence)))

        with self._lock:
            conn = self._conn()
            conn.execute(
                """
                INSERT INTO knowledge_items (
                    id, user_id, scope, kind, title, summary, rule,
                    source_url, source_domain, confidence, status, content_hash,
                    embedding, pinned, created_at, expires_at, last_used_at, use_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0)
                """,
                (
                    kid,
                    user_id,
                    scope or "user",
                    kind,
                    title.strip(),
                    summary.strip(),
                    rule.strip(),
                    source_url.strip(),
                    source_domain.strip().lower(),
                    eff_conf,
                    status,
                    c_hash,
                    embedding,
                    1 if pinned else 0,
                    now,
                    expires_at,
                ),
            )
            self._sync_fts(conn, kid, user_id, title.strip(), summary.strip(), rule.strip(), source_domain.strip().lower())
            conn.commit()
            row = conn.execute("SELECT * FROM knowledge_items WHERE id = ?", (kid,)).fetchone()
            return self._row_to_item(row)

    def get_item(self, user_id: str, item_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn().execute(
                "SELECT * FROM knowledge_items WHERE id = ? AND user_id = ?",
                (item_id, user_id),
            ).fetchone()
            return self._row_to_item(row) if row else None

    def has_content_hash(self, user_id: str, content_hash: str) -> bool:
        with self._lock:
            row = self._conn().execute(
                """
                SELECT 1 FROM knowledge_items
                WHERE user_id = ? AND content_hash = ? AND status != 'rejected'
                LIMIT 1
                """,
                (user_id, content_hash),
            ).fetchone()
            return row is not None

    def count_independent_domains_for_topic_claim(
        self,
        user_id: str,
        kind: str,
        tokens: List[str],
        exclude_domain: str = "",
    ) -> int:
        """Count distinct other domains supporting a related guideline/pattern claim for one user."""
        if not tokens:
            return 0
        with self._lock:
            rows = self._conn().execute(
                """
                SELECT source_domain, title, summary, rule
                FROM knowledge_items
                WHERE user_id = ? AND kind = ? AND status IN ('pending', 'approved')
                """,
                (user_id, kind),
            ).fetchall()
        tok_set = {t.lower() for t in tokens if len(t) >= 3}
        if not tok_set:
            return 0
        domains = set()
        ex_dom = (exclude_domain or "").strip().lower()
        for r in rows:
            dom = str(r["source_domain"] or "").strip().lower()
            if not dom or (ex_dom and dom == ex_dom):
                continue
            hay_tokens = set(re.findall(r"[a-z0-9]{3,}", f"{r['title']} {r['summary']} {r['rule']}".lower()))
            if not hay_tokens:
                continue
            overlap = len(tok_set & hay_tokens) / max(1, min(len(tok_set), len(hay_tokens)))
            if overlap >= 0.4:
                domains.add(dom)
        return len(domains)

    def list_items(
        self,
        user_id: str,
        *,
        status: Optional[str] = None,
        kind: Optional[str] = None,
        query: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        lim = max(1, min(500, int(limit)))
        clean_q = (query or "").strip()
        with self._lock:
            conn = self._conn()
            if clean_q:
                fts_expr = _build_fts_query(clean_q)
                if fts_expr:
                    sql = """
                        SELECT k.*
                        FROM knowledge_items k
                        JOIN knowledge_items_fts f ON f.item_id = k.id AND f.user_id = k.user_id
                        WHERE k.user_id = ? AND knowledge_items_fts MATCH ?
                    """
                    params: List[Any] = [user_id, fts_expr]
                    if status and status in VALID_ITEM_STATUSES:
                        sql += " AND k.status = ?"
                        params.append(status)
                    if kind and kind in VALID_ITEM_KINDS:
                        sql += " AND k.kind = ?"
                        params.append(kind)
                    sql += " ORDER BY k.pinned DESC, bm25(knowledge_items_fts) ASC, k.created_at DESC LIMIT ?"
                    params.append(lim)
                    try:
                        rows = conn.execute(sql, tuple(params)).fetchall()
                        if rows:
                            return [self._row_to_item(r) for r in rows]
                    except sqlite3.OperationalError:
                        pass

            sql = "SELECT * FROM knowledge_items WHERE user_id = ?"
            params = [user_id]
            if status and status in VALID_ITEM_STATUSES:
                sql += " AND status = ?"
                params.append(status)
            if kind and kind in VALID_ITEM_KINDS:
                sql += " AND kind = ?"
                params.append(kind)
            if clean_q:
                like = f"%{clean_q}%"
                sql += " AND (title LIKE ? OR summary LIKE ? OR rule LIKE ? OR source_domain LIKE ?)"
                params.extend([like, like, like, like])
            sql += " ORDER BY pinned DESC, created_at DESC LIMIT ?"
            params.append(lim)
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [self._row_to_item(r) for r in rows]

    def search_approved_for_retrieval(
        self,
        user_id: str,
        query: str,
        *,
        limit: int = 5,
        now: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Fast SQLite FTS5 BM25 retrieval scoped to user_id and non-expired approved notes."""
        cur_now = float(now if now is not None else time.time())
        lim = max(1, min(10, int(limit)))
        fts_expr = _build_fts_query(query)
        with self._lock:
            conn = self._conn()
            if fts_expr:
                try:
                    rows = conn.execute(
                        """
                        SELECT k.*, (-bm25(knowledge_items_fts)) AS fts_rank
                        FROM knowledge_items k
                        JOIN knowledge_items_fts f ON f.item_id = k.id AND f.user_id = k.user_id
                        WHERE k.user_id = ?
                          AND k.status = 'approved'
                          AND (k.expires_at IS NULL OR k.expires_at > ?)
                          AND knowledge_items_fts MATCH ?
                        ORDER BY k.pinned DESC, fts_rank DESC, k.confidence DESC, k.created_at DESC
                        LIMIT ?
                        """,
                        (user_id, cur_now, fts_expr, lim * 2),
                    ).fetchall()
                    if rows:
                        return [self._row_to_item(r) for r in rows[:lim]]
                except sqlite3.OperationalError:
                    pass

            # Fallback for non-FTS queries or pinned guidelines
            rows = conn.execute(
                """
                SELECT * FROM knowledge_items
                WHERE user_id = ?
                  AND status = 'approved'
                  AND (expires_at IS NULL OR expires_at > ?)
                  AND (pinned = 1 OR kind IN ('response_guideline', 'interaction_pattern'))
                ORDER BY pinned DESC, confidence DESC, use_count DESC, created_at DESC
                LIMIT ?
                """,
                (user_id, cur_now, lim),
            ).fetchall()
            return [self._row_to_item(r) for r in rows]

    def mark_items_used(self, user_id: str, item_ids: List[str], now: Optional[float] = None) -> None:
        if not item_ids:
            return
        ts = float(now if now is not None else time.time())
        clean_ids = [str(i) for i in item_ids if i]
        if not clean_ids:
            return
        placeholders = ",".join("?" for _ in clean_ids)
        with self._lock:
            conn = self._conn()
            conn.execute(
                f"""
                UPDATE knowledge_items
                SET last_used_at = ?, use_count = use_count + 1
                WHERE user_id = ? AND id IN ({placeholders})
                """,
                tuple([ts, user_id] + clean_ids),
            )
            conn.commit()

    def patch_item(
        self,
        user_id: str,
        item_id: str,
        *,
        action: Optional[str] = None,
        status: Optional[str] = None,
        pinned: Optional[bool] = None,
    ) -> Optional[Dict[str, Any]]:
        act = (action or "").strip().lower()
        next_status = status
        next_pin = pinned

        if act == "approve":
            next_status = "approved"
        elif act == "reject":
            next_status = "rejected"
        elif act == "archive":
            next_status = "archived"
        elif act == "pin":
            next_pin = True
        elif act == "unpin":
            next_pin = False
        elif act:
            raise ValueError(f"Unsupported action '{action}'")

        if next_status is not None and next_status not in VALID_ITEM_STATUSES:
            raise ValueError(f"Invalid status '{next_status}'")

        with self._lock:
            conn = self._conn()
            existing = conn.execute(
                "SELECT * FROM knowledge_items WHERE id = ? AND user_id = ?",
                (item_id, user_id),
            ).fetchone()
            if not existing:
                return None

            sets: List[str] = []
            vals: List[Any] = []
            if next_status is not None:
                sets.append("status = ?")
                vals.append(next_status)
            if next_pin is not None:
                sets.append("pinned = ?")
                vals.append(1 if next_pin else 0)
            if sets:
                vals.extend([item_id, user_id])
                conn.execute(
                    f"UPDATE knowledge_items SET {', '.join(sets)} WHERE id = ? AND user_id = ?",
                    tuple(vals),
                )
                conn.commit()
            row = conn.execute(
                "SELECT * FROM knowledge_items WHERE id = ? AND user_id = ?",
                (item_id, user_id),
            ).fetchone()
            return self._row_to_item(row) if row else None

    def delete_item(self, user_id: str, item_id: str) -> bool:
        with self._lock:
            conn = self._conn()
            cur = conn.execute(
                "DELETE FROM knowledge_items WHERE id = ? AND user_id = ?",
                (item_id, user_id),
            )
            conn.execute(
                "DELETE FROM knowledge_items_fts WHERE item_id = ? AND user_id = ?",
                (item_id, user_id),
            )
            conn.commit()
            return int(cur.rowcount or 0) > 0

    def get_status_summary(self, user_id: str) -> Dict[str, Any]:
        settings = self.ensure_user_initialized(user_id, seed_builtins=True)
        quotas = self.get_daily_usage(user_id)
        with self._lock:
            conn = self._conn()
            last_run_row = conn.execute(
                "SELECT * FROM discovery_runs WHERE user_id = ? ORDER BY started_at DESC LIMIT 1",
                (user_id,),
            ).fetchone()
            counts_rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM knowledge_items WHERE user_id = ? GROUP BY status",
                (user_id,),
            ).fetchall()
            counts = {r["status"]: int(r["cnt"] or 0) for r in counts_rows}
            topics_cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM discovery_topics WHERE user_id = ? AND status = 'active'",
                (user_id,),
            ).fetchone()
        return {
            "enabled": settings["enabled"],
            "updated_at": settings["updated_at"],
            "budgets": settings["budgets"],
            "quotas": quotas,
            "items_saved_today": quotas["items_saved_today"],
            "last_run": dict(last_run_row) if last_run_row else None,
            "counts": {
                "pending": counts.get("pending", 0),
                "approved": counts.get("approved", 0),
                "rejected": counts.get("rejected", 0),
                "expired": counts.get("expired", 0),
                "archived": counts.get("archived", 0),
            },
            "active_topics_count": int(topics_cnt_row["cnt"] or 0) if topics_cnt_row else 0,
        }

    # ------------------------------------------------------------------
    # MAINTENANCE / NIGHTLY CLEANUP
    # ------------------------------------------------------------------

    def cleanup_expired_and_unused(
        self,
        *,
        user_id: Optional[str] = None,
        archive_unused_days: int = 60,
        now: Optional[float] = None,
    ) -> Dict[str, int]:
        """Expire due items, archive unused non-pinned approved items, and dedupe content hashes."""
        cur_now = float(now if now is not None else time.time())
        stale_cutoff = cur_now - max(1, int(archive_unused_days)) * 86400.0
        with self._lock:
            conn = self._conn()
            user_filter = " AND user_id = ?" if user_id else ""
            params_exp: List[Any] = [cur_now]
            if user_id:
                params_exp.append(user_id)
            cur_exp = conn.execute(
                f"""
                UPDATE knowledge_items
                SET status = 'expired'
                WHERE status IN ('pending', 'approved')
                  AND expires_at IS NOT NULL
                  AND expires_at <= ?
                  {user_filter}
                """,
                tuple(params_exp),
            )

            params_arch: List[Any] = [stale_cutoff, stale_cutoff]
            if user_id:
                params_arch.append(user_id)
            cur_arch = conn.execute(
                f"""
                UPDATE knowledge_items
                SET status = 'archived'
                WHERE status = 'approved'
                  AND pinned = 0
                  AND use_count = 0
                  AND created_at <= ?
                  AND (last_used_at IS NULL OR last_used_at <= ?)
                  {user_filter}
                """,
                tuple(params_arch),
            )

            # Dedupe exact duplicate (user_id, content_hash) among non-rejected/archived rows, keeping newest/highest confidence
            dup_sql = """
                SELECT id, user_id, content_hash
                FROM knowledge_items
                WHERE status IN ('pending', 'approved')
            """
            dup_params: List[Any] = []
            if user_id:
                dup_sql += " AND user_id = ?"
                dup_params.append(user_id)
            dup_sql += " ORDER BY CASE status WHEN 'approved' THEN 0 ELSE 1 END, pinned DESC, confidence DESC, created_at DESC"
            seen_hashes = set()
            to_delete: List[Tuple[str, str]] = []
            for row in conn.execute(dup_sql, tuple(dup_params)).fetchall():
                key = (row["user_id"], row["content_hash"])
                if key in seen_hashes:
                    to_delete.append((row["id"], row["user_id"]))
                else:
                    seen_hashes.add(key)
            for kid, uid in to_delete:
                conn.execute("DELETE FROM knowledge_items WHERE id = ? AND user_id = ?", (kid, uid))
                conn.execute("DELETE FROM knowledge_items_fts WHERE item_id = ? AND user_id = ?", (kid, uid))

            conn.commit()
            return {
                "expired": int(cur_exp.rowcount or 0),
                "archived": int(cur_arch.rowcount or 0),
                "deduped": len(to_delete),
            }
