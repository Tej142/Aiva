"""Phase 1 tests: 8-step JARVIS cognitive loop, dynamic tool registry, SmartModelRouter, and failover."""

import asyncio
import json
import os
import unittest
from unittest.mock import MagicMock

from core.agent.llm_gateway import LLMGateway, LLMResponse, LLMToolCall
from core.agent.orchestrator import AgentOrchestrator
from core.agent.router import SmartModelRouter, parse_understand_json
from core.agent.tools.registry import ToolContext, ToolRegistry


class _StubLLMWithUnderstand:
    def __init__(self, understand_payload: dict, complete_fn):
        self._u = json.dumps(understand_payload)
        self._complete_fn = complete_fn
        self.understand_calls = []
        self.complete_calls = []

    async def understand(self, messages, **kwargs):
        self.understand_calls.append(messages)
        return LLMResponse(text=self._u, provider="groq", model="openai/gpt-oss-20b", first_token_ms=18.0)

    async def complete(self, messages, **kwargs):
        self.complete_calls.append({"messages": messages, "kwargs": kwargs})
        return await self._complete_fn(messages, **kwargs)


class TestJarvisPhase1Loop(unittest.TestCase):
    def test_self_registering_tool_decorator_and_risk_tier(self):
        reg = ToolRegistry()

        @reg.register_tool(
            name="ping_device",
            description="Check whether the user's laptop agent is online.",
            parameters={"type": "object", "properties": {}, "required": []},
            risk_tier=0,
            category="device",
        )
        async def _ping(args, ctx):
            return {"status": "success", "message": "Laptop online"}

        spec = reg.get("ping_device")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.risk_tier, 0)
        catalog = reg.describe_for_understand(channel="hud")
        self.assertEqual([t["name"] for t in catalog], ["ping_device"])
        res = asyncio.run(reg.execute("ping_device", {}, ToolContext(user_id="u1")))
        self.assertEqual(res["status"], "success")

    def test_env_provider_fallback_chain_and_failover(self):
        prev = os.environ.get("AIVA_FAST_PROVIDER_CHAIN")
        os.environ["AIVA_FAST_PROVIDER_CHAIN"] = "groq,gemini,mistral"
        try:
            gw = LLMGateway(secrets={"groq_api_key": "g1", "gemini_api_key": "m1"})
            self.assertEqual(gw.get_provider_chain(tier=1), ("groq", "gemini", "mistral"))

            called = []

            async def fail_groq(**kwargs):
                called.append("groq")
                raise RuntimeError("429 rate_limit exceeded")

            async def ok_gemini(**kwargs):
                called.append("gemini")
                return LLMResponse(text='{"intent":"chat"}', provider="gemini", model="gemini-2.5-flash-lite")

            gw._call_groq = fail_groq
            gw._call_gemini = ok_gemini

            resp = asyncio.run(gw.understand([{"role": "user", "content": "hi"}]))
            self.assertEqual(called, ["groq", "gemini"])
            self.assertEqual(resp.provider, "gemini")
        finally:
            if prev is None:
                os.environ.pop("AIVA_FAST_PROVIDER_CHAIN", None)
            else:
                os.environ["AIVA_FAST_PROVIDER_CHAIN"] = prev

    def test_simple_turn_skips_memory_and_planning_via_understand_json(self):
        reg = ToolRegistry()
        mem = MagicMock()
        mem.has_pending_confirmation = MagicMock(return_value=False)
        mem.handle_memory_intent = MagicMock(return_value=None)
        mem.get_user_display_name = MagicMock(return_value="Charan")
        mem.build_context = MagicMock(return_value="<memory>should_not_load</memory>")
        mem.get_working_messages = MagicMock(return_value=[])
        mem.observe = MagicMock()

        async def complete_fn(messages, **kwargs):
            return LLMResponse(text="4.", provider="groq", model="openai/gpt-oss-20b")

        gw = _StubLLMWithUnderstand(
            {
                "intent": "arithmetic",
                "entities": [],
                "complexity": "simple",
                "needs_memory": False,
                "needs_web": False,
                "tools_needed": [],
                "risk_tier": 0,
                "ambiguity": "none",
            },
            complete_fn,
        )
        dev_chan = MagicMock()
        dev_chan.is_device_online = MagicMock(return_value=True)
        orch = AgentOrchestrator(registry=reg, llm_gateway=gw, memory_engine=mem, device_channel=dev_chan)
        res = asyncio.run(orch.handle_turn("what is 2+2", user_id="u1", channel="hud"))
        self.assertEqual(res["response"], "4.")
        self.assertEqual(len(gw.understand_calls), 1)
        mem.build_context.assert_not_called()
        sys_msg = gw.complete_calls[0]["messages"][0]["content"]
        self.assertIn("device=online", sys_msg)

    def test_medium_turn_plans_executes_and_dynamic_json_escalates(self):
        reg = ToolRegistry()

        @reg.register_tool(
            name="draft_note",
            description="Create a quick draft note.",
            parameters={"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]},
            risk_tier=1,
        )
        async def _draft(args, ctx):
            return {"status": "success", "message": f"Drafted {args['title']}"}

        step = {"n": 0}

        async def complete_fn(messages, **kwargs):
            sys_c = str(messages[0].get("content", ""))
            if "planning module" in sys_c:
                return LLMResponse(text='{"plan": ["Gather context", "Create draft note"]}', provider="groq")
            step["n"] += 1
            if step["n"] == 1:
                return LLMResponse(text='{"escalate": true, "reason": "complex_synthesis"}', provider="groq")
            if step["n"] == 2:
                self.assertEqual(kwargs.get("tier"), 2)
                return LLMResponse(
                    tool_calls=[LLMToolCall(id="c1", name="draft_note", arguments={"title": "Sprint Plan"})],
                    provider="gemini",
                )
            return LLMResponse(text="Created the Sprint Plan note, Charan.", provider="gemini")

        mem = MagicMock()
        mem.has_pending_confirmation = MagicMock(return_value=False)
        mem.handle_memory_intent = MagicMock(return_value=None)
        mem.get_user_display_name = MagicMock(return_value="Charan")
        mem.build_context = MagicMock(return_value="<memory>Sprint on Monday</memory>")
        mem.get_working_messages = MagicMock(return_value=[])
        mem.observe = MagicMock()

        gw = _StubLLMWithUnderstand(
            {
                "intent": "create_note",
                "entities": ["Sprint Plan"],
                "complexity": "medium",
                "needs_memory": True,
                "needs_web": False,
                "tools_needed": ["draft_note"],
                "risk_tier": 1,
                "ambiguity": "none",
            },
            complete_fn,
        )
        orch = AgentOrchestrator(registry=reg, llm_gateway=gw, memory_engine=mem)
        events = []
        res = asyncio.run(orch.handle_turn("plan my sprint note", user_id="u1", on_event=events.append))
        self.assertEqual(res["tier"], 2)
        self.assertIn("draft_note", res["tools"])
        self.assertTrue(any(e.get("type") == "plan" for e in events))
        mem.build_context.assert_called_once()

    def test_verify_prevents_false_done_on_persistent_tool_failure(self):
        reg = ToolRegistry()

        @reg.register_tool(
            name="flaky_sync",
            description="Sync calendar events.",
            parameters={"type": "object", "properties": {}, "required": []},
            risk_tier=1,
        )
        async def _flaky(args, ctx):
            return {"status": "error", "error": "timeout", "message": "Calendar endpoint timed out"}

        step = {"n": 0}

        async def complete_fn(messages, **kwargs):
            step["n"] += 1
            if step["n"] in (1, 2):
                return LLMResponse(tool_calls=[LLMToolCall(id=f"c{step['n']}", name="flaky_sync", arguments={})])
            return LLMResponse(text="Done.")

        gw = _StubLLMWithUnderstand(
            {
                "intent": "sync_calendar",
                "entities": [],
                "complexity": "simple",
                "needs_memory": False,
                "needs_web": False,
                "tools_needed": ["flaky_sync"],
                "risk_tier": 1,
                "ambiguity": "none",
            },
            complete_fn,
        )
        orch = AgentOrchestrator(registry=reg, llm_gateway=gw)
        res = asyncio.run(orch.handle_turn("sync my calendar", user_id="u1"))
        self.assertNotEqual(res["response"].lower().strip(".!"), "done")
        self.assertIn("didn't succeed", res["response"].lower())

    def test_parse_understand_json_tolerates_markdown_fences(self):
        dec = parse_understand_json(
            '```json\n{"intent":"send_whatsapp","entities":["dad"],"complexity":"simple","needs_memory":true,"needs_web":false,"tools_needed":["whatsapp_send"],"risk_tier":2,"ambiguity":"none"}\n```'
        )
        self.assertEqual(dec.intent, "send_whatsapp")
        self.assertEqual(dec.entities, ["dad"])
        self.assertTrue(dec.needs_memory)
        self.assertEqual(dec.risk_tier, 2)


if __name__ == "__main__":
    unittest.main()
