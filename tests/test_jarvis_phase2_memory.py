"""Phase 2 tests: 5-layer SQLite memory, ADD/UPDATE/SUPERSEDE/NOOP writer, hybrid scoring, and legacy removal."""

import json
import os
import shutil
import tempfile
import time
import unittest

from core.memory.engine import MemoryEngine
from core.memory.extractor import ExtractionJob
from core.memory.models import EpisodeItem, MemoryItem, MemorySource, MemoryStatus, MemoryType, WorkingTurn, new_id
from core.memory.safety import contains_sensitive_data
from services.database_service import DatabaseService


class TestJarvisPhase2Memory(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="aiva_p2_mem_")
        self.db_path = os.path.join(self.tmpdir, "p2_mem.db")
        self.db = DatabaseService(self.db_path)
        self.uid_a = "user_a_p2"
        self.uid_b = "user_b_p2"
        self.db.create_user(self.uid_a, "a@example.com", "Charan")
        self.db.create_user(self.uid_b, "b@example.com", "Priya")
        self.embed_calls = 0

        def _fake_embed(text: str):
            self.embed_calls += 1
            low = (text or "").lower()
            if "sister" in low or "ananya" in low or "kavya" in low:
                return [1.0, 0.0, 0.0, 0.0]
            if "dad" in low or "ravi" in low:
                return [0.0, 1.0, 0.0, 0.0]
            if "music" in low or "jazz" in low:
                return [0.0, 0.0, 1.0, 0.0]
            return [0.25, 0.25, 0.25, 0.25]

        self.mem = MemoryEngine(
            self.db,
            embed_fn=_fake_embed,
            embedding_timeout_s=1.0,
            start_worker=False,
            enable_async_embeddings=False,
        )

    def tearDown(self):
        try:
            self.mem.shutdown()
        except Exception:
            pass
        try:
            conn = getattr(getattr(self.db, "_local", None), "conn", None)
            if conn is not None:
                conn.close()
                self.db._local.conn = None
        except Exception:
            pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_five_memory_tables_and_ram_working_state(self):
        conn = self.db.get_connection()
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for req in ("memories", "memories_fts", "entities", "episodes", "procedures"):
            self.assertIn(req, tables)

        mem_cols = {r["name"] for r in conn.execute("PRAGMA table_info(memories)").fetchall()}
        self.assertIn("embedding", mem_cols)
        ent_cols = {r["name"] for r in conn.execute("PRAGMA table_info(entities)").fetchall()}
        for col in ("aliases", "relation", "phone", "notes"):
            self.assertIn(col, ent_cols)

        # RAM working memory tracks turns + rolling summary + task state
        for i in range(15):
            self.mem.observe(self.uid_a, {"user": f"turn {i}", "assistant": f"reply {i}"}, session_id="s1")
        self.mem.store.update_working_task_state(self.uid_a, {"current_step": 2}, session_id="s1")
        wstate = self.mem.store.get_working_state(self.uid_a, session_id="s1")
        self.assertLessEqual(len(wstate["turns"]), 12)
        self.assertTrue(wstate["rolling_summary"])
        self.assertEqual(wstate["task_state"]["current_step"], 2)

    def test_memory_writer_reconcile_add_supersede_update_noop_and_isolation(self):
        # Mock LLM responding differently for extraction vs reconciliation
        def _llm_writer(messages):
            sys_c = messages[0]["content"]
            user_c = messages[-1]["content"]
            if "Compare the new candidate fact" in sys_c:
                if "Kavya" in user_c and "Ananya" in user_c:
                    # Extract first quoted id cleanly
                    import re
                    m = re.search(r'id="([^"]+)"', user_c)
                    return json.dumps({"action": "SUPERSEDE", "target_id": m.group(1), "content": "My sister's name is Kavya"})
                return json.dumps({"action": "ADD", "target_id": None, "content": ""})
            if "Kavya" in user_c:
                return json.dumps({
                    "memories": [{"type": "semantic", "content": "My sister's name is Kavya", "summary": "Sister: Kavya", "entities": ["Kavya"], "importance": 0.9, "confidence": 0.95, "source": "user_said"}],
                    "entities": [{"name": "Kavya", "kind": "person", "aliases": ["sis"], "relation": "sister", "notes": "Updated sister name"}],
                    "episode_summary": "User corrected sister's name to Kavya",
                    "procedures": [{"trigger_phrase": "good morning", "steps": ["greet", "weather", "reminders"]}],
                })
            return json.dumps({
                "memories": [{"type": "semantic", "content": "My sister's name is Ananya", "summary": "Sister: Ananya", "entities": ["Ananya"], "importance": 0.9, "confidence": 0.95, "source": "user_said"}],
                "entities": [{"name": "Ananya", "kind": "person", "aliases": ["sis"], "relation": "sister"}],
                "episode_summary": "User mentioned sister Ananya",
                "procedures": [],
            })

        self.mem.extractor._custom_llm_call = _llm_writer
        self.mem.extractor.process_job(
            ExtractionJob(user_id=self.uid_a, channel="hud", turns=[WorkingTurn(role="user", content="My sister's name is Ananya")])
        )
        # Contradiction supersedes Ananya -> Kavya
        self.mem.extractor.process_job(
            ExtractionJob(user_id=self.uid_a, channel="hud", turns=[WorkingTurn(role="user", content="Actually my sister's name is Kavya")])
        )

        active = self.mem.store.list_memories(self.uid_a, mem_type="semantic", status="active")
        self.assertEqual(len(active), 1)
        self.assertIn("Kavya", active[0].content)

        superseded = self.mem.store.list_memories(self.uid_a, mem_type="semantic", status="superseded")
        self.assertEqual(len(superseded), 1)
        self.assertEqual(superseded[0].superseded_by, active[0].id)

        # Episodes & procedures populated for uid_a only
        self.assertEqual(len(self.mem.list_episodes(self.uid_a)), 2)
        self.assertIsNotNone(self.mem.match_procedure(self.uid_a, "good morning aiva"))
        self.assertEqual(self.mem.list_memories(self.uid_b), [])
        self.assertEqual(self.mem.list_episodes(self.uid_b), [])
        self.assertIsNone(self.mem.match_procedure(self.uid_b, "good morning"))

        # "What do you remember about sister" lists Kavya + routine/episode check
        about_resp = self.mem.handle_memory_intent(self.uid_a, "what do you remember about Kavya")
        self.assertIn("Kavya", about_resp["response"])

        # "Forget Kavya" hard-deletes from memories, FTS, episodes
        forget_resp = self.mem.handle_memory_intent(self.uid_a, "forget Kavya")
        self.assertGreaterEqual(forget_resp["deleted"], 1)
        self.assertEqual(self.mem.store.list_memories(self.uid_a, mem_type="semantic", status="active"), [])
        self.assertEqual([e for e in self.mem.list_episodes(self.uid_a) if "Kavya" in e["summary"]], [])

    def test_hybrid_scoring_embedding_cache_and_sensitive_env_block(self):
        self.assertTrue(contains_sensitive_data("GROQ_API_KEY=gsk_supersecretkey12345")[0])
        self.assertTrue(contains_sensitive_data("JWT_SECRET=mysecretvalue123")[0])

        item = MemoryItem(
            id=new_id(),
            user_id=self.uid_a,
            type=MemoryType.SEMANTIC.value,
            content="Dad's name is Ravi and he wakes at 6",
            summary="Dad = Ravi",
            entities=["Dad", "Ravi"],
            importance=0.9,
            confidence=0.95,
            source=MemorySource.USER_SAID.value,
        )
        ok, _ = self.mem.store.insert_memory(item)
        self.assertTrue(ok)
        self.assertTrue(self.mem.embeddings.embed_memory_item(self.uid_a, item))
        row = self.db.get_connection().execute("SELECT embedding FROM memories WHERE id = ?", (item.id,)).fetchone()
        self.assertIsNotNone(row["embedding"])

        calls_before = self.embed_calls
        # Cached embedding reused for identical content
        self.assertIsNotNone(self.mem.embeddings.get_embedding_sync(item.content))
        self.assertEqual(self.embed_calls, calls_before)

        hits = self.mem.retriever.search(self.uid_a, "Dad Ravi", top_k=5, entities=["Dad"])
        self.assertEqual(len(hits), 1)
        refetched = self.mem.store.get_memory(self.uid_a, item.id)
        self.assertEqual(refetched.access_count, 1)

    def test_legacy_services_removed(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel in (
            "core/agents/memory_agent.py",
            "services/context_resolver_service.py",
            "services/intent_classifier_service.py",
            "services/intent_router_service.py",
            "services/task_pattern_service.py",
        ):
            self.assertFalse(os.path.exists(os.path.join(root, rel)), f"Legacy file should be removed: {rel}")


if __name__ == "__main__":
    unittest.main()
