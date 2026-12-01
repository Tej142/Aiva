"""Phase 3 tests: Query rewrite, DDG/Brave/Tavily fallback, page extract, conflict detection, TTL cache, WhatsApp format."""

import asyncio
import os
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock

from core.agents.research_agent import ResearchAgent
from core.memory.engine import MemoryEngine
from services.database_service import DatabaseService
from services.web_search_service import (
    WebSearchPipeline,
    detect_source_conflicts,
    format_for_whatsapp,
    get_cache_ttl_seconds,
    is_time_sensitive_query,
    rewrite_search_queries,
)


class TestJarvisPhase3WebSearch(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="aiva_p3_web_")
        self.db = DatabaseService(os.path.join(self.tmpdir, "p3.db"))
        self.uid = "user_p3"
        self.db.create_user(self.uid, "p3@example.com", "Charan")
        self.mem = MemoryEngine(self.db, start_worker=False, enable_async_embeddings=False)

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

    def test_query_rewrite_and_ttl_buckets(self):
        qs = rewrite_search_queries("look up who won the India vs Australia match last night?")
        self.assertGreaterEqual(len(qs), 1)
        self.assertLessEqual(len(qs), 3)

        self.assertTrue(is_time_sensitive_query("Who won the match last night"))
        self.assertTrue(is_time_sensitive_query("weather forecast today"))
        self.assertFalse(is_time_sensitive_query("capital of France"))

        news_ttl = get_cache_ttl_seconds("latest cricket score today")
        gen_ttl = get_cache_ttl_seconds("photosynthesis mechanism")
        self.assertLess(news_ttl, gen_ttl)

    def test_ddg_fallback_page_extraction_conflict_cache_and_whatsapp_format(self):
        ddg_calls = []

        def fake_ddg(q, limit):
            ddg_calls.append(q)
            return [
                {"title": "ESPN Score", "url": "https://espncricinfo.com/live", "content": "Final score 210-4"},
                {"title": "Cricbuzz", "url": "https://cricbuzz.com/live", "content": "Match score 212-5"},
            ]

        fetch_calls = []

        async def fake_fetch(url):
            fetch_calls.append(url)
            return {"status": "success", "content": f"Extracted match report from {url}: India chased target in final over."}

        pipeline = WebSearchPipeline(tavily_service=None, ddg_fn=fake_ddg, fetch_fn=fake_fetch)
        mistral = MagicMock()
        mistral.summarize_research = AsyncMock(return_value="India won by 5 wickets in a tight finish.")
        mistral.extract_knowledge = AsyncMock(return_value={"facts": ["India chased target in final over"]})

        agent = ResearchAgent(
            tavily_service=None,
            mistral_service=mistral,
            memory_engine=self.mem,
            search_pipeline=pipeline,
        )

        res1 = asyncio.run(
            agent.perform_research(
                "who won the match last night",
                user_id=self.uid,
                format_for="whatsapp",
            )
        )
        self.assertIsNotNone(res1)
        self.assertFalse(res1["cached"])
        self.assertTrue(res1["fresh"])
        self.assertEqual(len(fetch_calls), 2)
        self.assertIn("Sources report differing figures", res1["summary"])
        self.assertIn("Sources:", res1["whatsapp_text"])
        self.assertGreaterEqual(len(ddg_calls), 1)

        # Second call within TTL hits cache without calling DDG again
        calls_after_first = len(ddg_calls)
        res2 = asyncio.run(
            agent.perform_research(
                "who won the match last night",
                user_id=self.uid,
                format_for="whatsapp",
            )
        )
        self.assertTrue(res2["cached"])
        self.assertFalse(res2["fresh"])
        self.assertEqual(len(ddg_calls), calls_after_first)
        self.assertIn("Sources:", res2["whatsapp_text"])

    def test_whatsapp_formatting_strips_heavy_markdown(self):
        out = format_for_whatsapp(
            "## Match Summary\n**India** beat **Australia** cleanly.\n```ignore```\nLine 2",
            [{"title": "ESPN", "url": "https://www.espn.com/cricket"}],
        )
        self.assertNotIn("##", out)
        self.assertNotIn("**", out)
        self.assertIn("Sources: ESPN (espn.com)", out)
        self.assertIsNotNone(
            detect_source_conflicts([
                {"title": "A", "content": "Team won 3-1"},
                {"title": "B", "content": "Team won 2-1"},
            ])
        )


if __name__ == "__main__":
    unittest.main()
