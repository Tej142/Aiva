"""Phase 5 + All 5 Acceptance Tests for JARVIS Architecture."""

import asyncio
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import MagicMock

from core.agent.llm_gateway import LLMResponse, LLMToolCall
from core.agent.orchestrator import AgentOrchestrator
from core.agent.tools.builtin import register_builtin_tools
from core.agent.tools.registry import ToolRegistry
from core.agents.research_agent import ResearchAgent
from core.memory.engine import MemoryEngine
from core.memory.extractor import ExtractionJob
from core.memory.models import EpisodeItem, MemoryItem, MemorySource, MemoryStatus, MemoryType, ReminderItem, ReminderStatus, WorkingTurn, new_id
from services.database_service import DatabaseService
from services.web_search_service import WebSearchPipeline
from services.whatsapp_service import WhatsAppService


class _DualLLMStub:
    def __init__(self, understand_fn, complete_fn):
        self._u = understand_fn
        self._c = complete_fn

    async def understand(self, messages, **kwargs):
        txt = self._u(messages[-1]["content"])
        return LLMResponse(text=txt, provider="groq", model="openai/gpt-oss-20b", first_token_ms=10.0)

    async def complete(self, messages, **kwargs):
        return await self._c(messages, **kwargs)


class TestJarvisPhase5AndAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="aiva_p5_acc_")
        self._old_env_file = os.environ.get("AIVA_ENV_FILE")
        self.env_path = os.path.join(self.tmpdir, ".env")
        with open(self.env_path, "w", encoding="utf-8") as fh:
            fh.write("AIVA_ADMIN_EMAIL=charanpc1420091@gmail.com\nAIVA_USER_CAN_SEND_WHATSAPP=false\n")
        os.environ["AIVA_ENV_FILE"] = self.env_path

        self.db = DatabaseService(os.path.join(self.tmpdir, "acc.db"))
        self.uid1 = "user_charan_acc"
        self.uid2 = "user_other_acc"
        self.db.create_user(self.uid1, "charanpc1420091@gmail.com", "Charan", gate_state="active")
        self.db.create_user(self.uid2, "other@example.com", "Alex", gate_state="active")
        self.db.add_whatsapp_contact(self.uid1, "Dad", "+919959552109", aliases=["dad", "papa"], trusted=True)

        self.mem = MemoryEngine(self.db, start_worker=False, enable_async_embeddings=False)
        self.wa = WhatsAppService(db=self.db, kernel=None)
        self.sent_wa = []

        async def _fake_wa_send(phone_e164, text, user_id=None, **kwargs):
            self.sent_wa.append((phone_e164, text, kwargs))
            return {"status": "success"}

        self.wa.send_whatsapp_message = _fake_wa_send

        self.ddg_calls = 0

        def _fake_ddg(query, limit):
            self.ddg_calls += 1
            return [
                {"title": "ESPN Match Center", "url": "https://espncricinfo.com/last-night", "content": "India beat Australia by 6 wickets last night."},
            ]

        async def _fake_fetch(url):
            return {"status": "success", "content": "Full report: India chased 185 cleanly last night."}

        self.research = ResearchAgent(
            memory_engine=self.mem,
            search_pipeline=WebSearchPipeline(ddg_fn=_fake_ddg, fetch_fn=_fake_fetch),
        )
        self.registry = ToolRegistry()
        register_builtin_tools(
            self.registry,
            research_agent=self.research,
            whatsapp_service=self.wa,
            memory_engine=self.mem,
            db=self.db,
        )

    def tearDown(self):
        if self._old_env_file is None:
            os.environ.pop("AIVA_ENV_FILE", None)
        else:
            os.environ["AIVA_ENV_FILE"] = self._old_env_file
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

    def test_acceptance_1_message_dad_under_3_seconds(self):
        """Acceptance 1: 'message dad to come early' executes under 3s without signature."""
        step = {"n": 0}

        def _u(inp):
            return json.dumps({
                "intent": "send_whatsapp",
                "entities": ["dad"],
                "complexity": "simple",
                "needs_memory": True,
                "needs_web": False,
                "tools_needed": ["whatsapp_send"],
                "risk_tier": 2,
                "ambiguity": "none",
            })

        async def _c(messages, **kwargs):
            step["n"] += 1
            if step["n"] == 1:
                return LLMResponse(
                    tool_calls=[LLMToolCall(id="c1", name="whatsapp_send", arguments={"contact": "Dad", "message": "Please come home early today."})],
                    provider="groq",
                )
            return LLMResponse(text="Sent to Dad.", provider="groq")

        orch = AgentOrchestrator(registry=self.registry, llm_gateway=_DualLLMStub(_u, _c), memory_engine=self.mem)
        t0 = time.perf_counter()
        res = asyncio.run(orch.handle_turn("message dad to come early", user_id=self.uid1, channel="hud"))
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 3.0)
        self.assertIn("whatsapp_send", res["tools"])
        self.assertEqual(len(self.sent_wa), 1)
        self.assertEqual(self.sent_wa[0][1], "Please come home early today.")
        self.assertTrue(self.sent_wa[0][2].get("raw_verbatim"))
        self.assertIn("Sent to Dad", res["response"])

    def test_acceptance_2_and_3_new_session_memory_and_contradiction_supersession(self):
        """Acceptance 2 & 3: 'my sister's name is X' recalled in new session; 'actually it's Y' supersedes."""
        def _extract_llm(msgs):
            sys_c = msgs[0]["content"]
            user_c = msgs[-1]["content"]
            if "Compare the new candidate fact" in sys_c:
                import re
                m = re.search(r'id="([^"]+)"', user_c)
                if m and "Yara" in user_c:
                    return json.dumps({"action": "SUPERSEDE", "target_id": m.group(1), "content": "My sister's name is Yara"})
                return json.dumps({"action": "ADD", "target_id": None, "content": ""})
            if "Yara" in user_c:
                return json.dumps({
                    "memories": [{"type": "semantic", "content": "My sister's name is Yara", "summary": "Sister is Yara", "entities": ["sister", "Yara"], "importance": 0.9, "confidence": 0.95, "source": "user_said"}],
                    "entities": [],
                    "relations": [],
                })
            return json.dumps({
                "memories": [{"type": "semantic", "content": "My sister's name is Xena", "summary": "Sister is Xena", "entities": ["sister", "Xena"], "importance": 0.9, "confidence": 0.95, "source": "user_said"}],
                "entities": [],
                "relations": [],
            })

        self.mem.extractor._custom_llm_call = _extract_llm
        # Session 1 learns Xena
        self.mem.extractor.process_job(
            ExtractionJob(user_id=self.uid1, channel="hud", turns=[WorkingTurn(role="user", content="My sister's name is Xena", session_id="s1")])
        )

        # New session s2 checks recalled prompt context knows Xena
        captured_prompt = {}

        def _u(inp):
            return json.dumps({
                "intent": "memory_query",
                "entities": ["sister"],
                "complexity": "simple",
                "needs_memory": True,
                "needs_web": False,
                "tools_needed": [],
                "risk_tier": 0,
                "ambiguity": "none",
            })

        async def _c(messages, **kwargs):
            captured_prompt["sys"] = messages[0]["content"]
            return LLMResponse(text="Your sister's name is Xena.", provider="groq")

        orch = AgentOrchestrator(registry=self.registry, llm_gateway=_DualLLMStub(_u, _c), memory_engine=self.mem)
        res1 = asyncio.run(orch.handle_turn("What is my sister's name?", user_id=self.uid1, session_id="brand_new_session"))
        self.assertIn("Xena", captured_prompt["sys"])
        self.assertIn("Xena", res1["response"])

        # Acceptance 3: contradiction "actually it's Yara" supersedes Xena cleanly
        self.mem.extractor.process_job(
            ExtractionJob(user_id=self.uid1, channel="hud", turns=[WorkingTurn(role="user", content="Actually my sister's name is Yara", session_id="brand_new_session")])
        )
        active = self.mem.store.list_memories(self.uid1, mem_type="semantic", status="active")
        self.assertEqual(len(active), 1)
        self.assertIn("Yara", active[0].content)
        superseded = self.mem.store.list_memories(self.uid1, mem_type="semantic", status="superseded")
        self.assertEqual(len(superseded), 1)
        self.assertEqual(superseded[0].superseded_by, active[0].id)

    def test_acceptance_4_web_search_selective_triggering(self):
        """Acceptance 4: Match score triggers web search with sources; capital of France does not."""
        def _u(inp):
            low = inp.lower()
            if "match" in low:
                return json.dumps({
                    "intent": "sports_score",
                    "entities": ["match"],
                    "complexity": "simple",
                    "needs_memory": False,
                    "needs_web": True,
                    "tools_needed": ["web_research"],
                    "risk_tier": 0,
                    "ambiguity": "none",
                })
            return json.dumps({
                "intent": "general_fact",
                "entities": ["France"],
                "complexity": "simple",
                "needs_memory": False,
                "needs_web": False,
                "tools_needed": [],
                "risk_tier": 0,
                "ambiguity": "none",
            })

        async def _c(messages, **kwargs):
            user_text = messages[-1]["content"]
            if "match" in user_text.lower() and not any("Tool execution results" in str(m.get("content", "")) for m in messages):
                return LLMResponse(tool_calls=[LLMToolCall(id="w1", name="web_research", arguments={"query": "who won the match last night"})])
            if any("Tool execution results" in str(m.get("content", "")) for m in messages):
                return LLMResponse(text="India won by 6 wickets last night (ESPN Match Center).")
            return LLMResponse(text="Paris.")

        orch = AgentOrchestrator(registry=self.registry, llm_gateway=_DualLLMStub(_u, _c), memory_engine=self.mem)
        res_match = asyncio.run(orch.handle_turn("Who won the match last night", user_id=self.uid1))
        self.assertIn("web_research", res_match["tools"])
        self.assertGreaterEqual(len(res_match["sources"]), 1)
        self.assertGreaterEqual(self.ddg_calls, 1)

        calls_before = self.ddg_calls
        res_paris = asyncio.run(orch.handle_turn("capital of France", user_id=self.uid1))
        self.assertEqual(res_paris["tools"], [])
        self.assertEqual(self.ddg_calls, calls_before)
        self.assertIn("Paris", res_paris["response"])

    def test_acceptance_5_strict_multi_user_isolation(self):
        """Acceptance 5: Two users never see each other's memories."""
        self.mem.store.insert_memory(
            MemoryItem(
                id=new_id(),
                user_id=self.uid1,
                type=MemoryType.SEMANTIC.value,
                content="User1 secret project is Helios",
                summary="Project Helios",
                entities=["Helios"],
                importance=0.9,
            )
        )
        self.mem.store.insert_memory(
            MemoryItem(
                id=new_id(),
                user_id=self.uid2,
                type=MemoryType.SEMANTIC.value,
                content="User2 project is Apollo",
                summary="Project Apollo",
                entities=["Apollo"],
                importance=0.9,
            )
        )
        r1 = self.mem.recall(self.uid1, "project", top_k=5)
        r2 = self.mem.recall(self.uid2, "project", top_k=5)
        txt1 = " ".join(m["content"] for m in r1["memories"])
        txt2 = " ".join(m["content"] for m in r2["memories"])
        self.assertIn("Helios", txt1)
        self.assertNotIn("Apollo", txt1)
        self.assertIn("Apollo", txt2)
        self.assertNotIn("Helios", txt2)

    def test_phase5_proactivity_stop_suggesting_slow_narration_and_consolidation(self):
        """Verify 'stop suggesting' sticks, >3s slow narration fires, and nightly consolidation promotes episodes."""
        # Upcoming reminder within 1 hour
        self.mem.store.create_reminder(
            ReminderItem(
                id=new_id(),
                user_id=self.uid1,
                text="Join standup",
                due_at=time.time() + 1800,
                channel="hud",
                status=ReminderStatus.PENDING.value,
            )
        )
        hint_before = self.mem.get_proactive_hint(self.uid1, is_casual_or_session_start=True)
        self.assertIn("Join standup", hint_before)

        # User says "stop suggesting" -> persists in user_settings
        stop_res = self.mem.handle_memory_intent(self.uid1, "stop suggesting")
        self.assertIn("stop proactive suggestions", stop_res["response"].lower())
        self.assertIsNone(self.mem.get_proactive_hint(self.uid1, is_casual_or_session_start=True))
        # Fresh MemoryEngine instance on same DB still respects saved setting
        mem_reloaded = MemoryEngine(self.db, start_worker=False, enable_async_embeddings=False)
        self.assertIsNone(mem_reloaded.get_proactive_hint(self.uid1, is_casual_or_session_start=True))
        mem_reloaded.shutdown()

        # Nightly consolidation: 3 repeated episodes -> promoted to semantic fact + unused decay
        for i in range(3):
            self.mem.store.insert_episode(
                EpisodeItem(id=new_id(), user_id=self.uid1, summary="Checked morning server health")
            )
        old_ts = time.time() - 40 * 86400
        low_item = MemoryItem(
            id=new_id(),
            user_id=self.uid1,
            type=MemoryType.SEMANTIC.value,
            content="Old minor preference",
            summary="Old minor",
            importance=0.4,
            created_at=old_ts,
            last_accessed=old_ts,
            access_count=0,
        )
        self.mem.store.insert_memory(low_item)
        stats = self.mem.consolidator.consolidate_user(self.uid1)
        self.assertGreaterEqual(stats["episodes_promoted"], 1)
        self.assertGreaterEqual(stats["decayed"], 1)
        sem_contents = [m.content for m in self.mem.store.list_memories(self.uid1, mem_type="semantic")]
        self.assertTrue(any("Checked morning server health" in c for c in sem_contents))

        # Slow >3s narration test (using small test delay override)
        def _u_simple(inp):
            return json.dumps({
                "intent": "chat",
                "entities": [],
                "complexity": "simple",
                "needs_memory": False,
                "needs_web": False,
                "tools_needed": [],
                "risk_tier": 0,
                "ambiguity": "none",
            })

        async def _slow_c(messages, **kwargs):
            await asyncio.sleep(0.08)
            return LLMResponse(text="Ready, Charan.")

        orch = AgentOrchestrator(registry=self.registry, llm_gateway=_DualLLMStub(_u_simple, _slow_c), memory_engine=self.mem)
        orch.SLOW_NARRATION_DELAY_S = 0.02
        events = []
        asyncio.run(orch.handle_turn("hello", user_id=self.uid1, on_event=events.append))
        self.assertTrue(any(e.get("narration") is True for e in events))


if __name__ == "__main__":
    unittest.main()
