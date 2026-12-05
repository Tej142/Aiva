"""Agent Core loop orchestrating the 8-step JARVIS cognitive cycle:
PERCEIVE -> UNDERSTAND -> RECALL -> PLAN -> ACT -> VERIFY -> RESPOND -> LEARN.
"""

import asyncio
from datetime import datetime
import json
import os
import re
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from core.agent.llm_gateway import LLMGateway
from core.agent.policy import (
    fence_tool_result,
    is_cancel_phrase,
    is_confirmation_phrase,
)
from core.agent.prompts import (
    get_examples_content,
    get_tier1_prompt_template,
    get_tier2_prompt_template,
)
from core.agent.router import SmartModelRouter, TieredRouter, UnderstandDecision
from core.agent.shaper import (
    get_next_details_chunk,
    is_details_followup_phrase,
    normalize_sources,
    shape_response,
)
from core.agent.telemetry import (
    TelemetryRecorder,
    log_agent,
    normalize_check_verdict,
    normalize_escalation_reason,
)
from core.agent.tools.registry import ToolContext, ToolRegistry


def _derive_tag(tools_used: List[str], hint: str = "conversation") -> str:
    """Derive telemetry category strictly from execution outcome rather than guesses."""
    if not tools_used:
        return hint or "conversation"
    if "web_research" in tools_used:
        return "research"
    if any(t in ("recall", "create_reminder") for t in tools_used):
        return "memory"
    return "action"


class AgentOrchestrator:
    """Async agent loop with <=6 steps, timeouts, parallel read/low tools, policy & memory pinning."""

    MAX_STEPS = 6
    PER_STEP_TIMEOUT_S = 20.0
    TOTAL_TIMEOUT_S = 55.0

    @classmethod
    def get_tier2_max_steps(cls) -> int:
        try:
            val = int(os.environ.get("AIVA_TIER2_MAX_STEPS", str(cls.MAX_STEPS)))
            return max(1, min(val, 20))
        except (ValueError, TypeError):
            return cls.MAX_STEPS

    @classmethod
    def get_text_total_timeout_s(cls) -> float:
        try:
            val = float(os.environ.get("AIVA_TEXT_TOTAL_TIMEOUT_S", str(cls.TOTAL_TIMEOUT_S)))
            return max(5.0, min(val, 300.0))
        except (ValueError, TypeError):
            return cls.TOTAL_TIMEOUT_S

    @classmethod
    def is_planning_enabled(cls) -> bool:
        return os.environ.get("AIVA_ENABLE_PLANNING", "1").strip().lower() not in ("0", "false", "no", "off")

    @classmethod
    def is_self_check_enabled(cls) -> bool:
        return os.environ.get("AIVA_ENABLE_SELF_CHECK", "1").strip().lower() not in ("0", "false", "no", "off")

    @classmethod
    def get_tier1_max_prompt_tokens(cls) -> int:
        try:
            val = int(os.environ.get("AIVA_TIER1_MAX_PROMPT_TOKENS", "3072"))
            return max(512, min(val, 16384))
        except (ValueError, TypeError):
            return 3072

    @classmethod
    def get_tier2_max_prompt_tokens(cls) -> int:
        try:
            val = int(os.environ.get("AIVA_TIER2_MAX_PROMPT_TOKENS", "6144"))
            return max(1024, min(val, 32768))
        except (ValueError, TypeError):
            return 6144

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Heuristic estimation of token count (~4 characters per token)."""
        return max(1, len(text) // 4)

    @classmethod
    def cap_prompt_messages(cls, messages: List[Dict[str, Any]], max_tokens: int) -> List[Dict[str, Any]]:
        """Cap total prompt tokens per tier by trimming older history, keeping system prompt and user input."""
        if not messages or len(messages) <= 2:
            return messages

        total_est = sum(cls._estimate_tokens(str(m.get("content", ""))) for m in messages)
        if total_est <= max_tokens:
            return messages

        # Preserve messages[0] (system prompt) and messages[-1] (latest user message / tool results)
        sys_msg = messages[0]
        latest_msg = messages[-1]
        mid = list(messages[1:-1])

        while mid and sum(cls._estimate_tokens(str(m.get("content", ""))) for m in [sys_msg] + mid + [latest_msg]) > max_tokens:
            mid.pop(0)  # Evict oldest history message

        return [sys_msg] + mid + [latest_msg]

    async def _generate_plan(
        self,
        query: str,
        *,
        tier: int = 2,
        timeout_s: float = 15.0,
    ) -> List[str]:
        """Emit a short structured JSON plan (max 5 steps) on Tier 2 / escalated turns."""
        plan_prompt = [
            {
                "role": "system",
                "content": (
                    "You are AIVA's planning module. Produce a concise, actionable execution plan "
                    "for the user's task as a JSON object with a single 'plan' key containing a list "
                    "of at most 5 brief steps. Output ONLY valid JSON in format: "
                    '{"plan": ["step 1", "step 2", ...]}'
                ),
            },
            {
                "role": "user",
                "content": f"Task: {query}",
            },
        ]
        try:
            resp = await self.llm_gateway.complete(
                plan_prompt,
                tier=tier,
                reasoning_effort="low",
                stream=False,
                timeout_s=timeout_s,
            )
            text = (resp.text or "").strip()
            if "```" in text:
                m_fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
                if m_fence:
                    text = m_fence.group(1).strip()
            m_obj = re.search(r"\{.*\}", text, re.DOTALL)
            if m_obj:
                data = json.loads(m_obj.group(0))
                if isinstance(data, dict) and "plan" in data and isinstance(data["plan"], list):
                    clean = [str(s).strip() for s in data["plan"] if str(s).strip()]
                    return clean[:5]
        except Exception as err:
            log_agent("plan", 0.0, "error", err=type(err).__name__)
        return []

    async def _run_self_check(
        self,
        *,
        user_input: str,
        draft_text: str,
        tool_results_summary: str,
        tier: int = 2,
        timeout_s: float = 12.0,
    ) -> Tuple[str, float]:
        """Run ONE self-check call on Tier 2: verdict: answers | partial | wrong."""
        t_c0 = time.perf_counter()
        prompt = [
            {
                "role": "system",
                "content": (
                    "Evaluate whether the draft answer fully answers the user's request using the tool results.\n"
                    "Respond with ONE line in the format:\n"
                    "verdict: answers | partial | wrong"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"User request: {user_input}\n\n"
                    f"Tool results summary: {tool_results_summary[:1500]}\n\n"
                    f"Draft answer: {draft_text[:1500]}\n\n"
                    "Does the draft answer fully answer the user's request using the tool results? verdict: answers | partial | wrong"
                ),
            },
        ]
        try:
            resp = await self.llm_gateway.complete(
                prompt,
                tier=tier,
                reasoning_effort="low",
                stream=False,
                timeout_s=timeout_s,
            )
            check_ms = (time.perf_counter() - t_c0) * 1000
            verdict = normalize_check_verdict(resp.text)
            return verdict, check_ms
        except Exception as err:
            check_ms = (time.perf_counter() - t_c0) * 1000
            log_agent("check", duration_ms=check_ms, status="error", err=type(err).__name__)
            return "answers", check_ms

    def __init__(
        self,
        *,
        registry: ToolRegistry,
        llm_gateway: Any,
        memory_engine: Any = None,
        telemetry: Optional[TelemetryRecorder] = None,
        task_pattern_service: Any = None,
        router: Optional[TieredRouter] = None,
        smart_router: Optional[SmartModelRouter] = None,
        device_channel: Any = None,
        discovery_retriever: Any = None,
        discovery_scheduler: Any = None,
    ):
        self.registry = registry
        self.llm_gateway = llm_gateway
        self.memory_engine = memory_engine
        self.telemetry = telemetry or TelemetryRecorder()
        self.task_pattern_service = task_pattern_service
        self.router = router or TieredRouter()
        self.smart_router = smart_router or SmartModelRouter()
        self.device_channel = device_channel
        self.discovery_scheduler = discovery_scheduler
        if discovery_retriever is not None:
            self.discovery_retriever = discovery_retriever
        elif memory_engine is not None and getattr(memory_engine, "db", None) is not None:
            try:
                from core.discovery.retriever import DiscoveryRetriever
                from core.discovery.store import DiscoveryStore

                self.discovery_retriever = DiscoveryRetriever(
                    DiscoveryStore(memory_engine.db),
                    embedding_provider=getattr(memory_engine, "embeddings", None),
                )
            except Exception:
                self.discovery_retriever = None
        else:
            self.discovery_retriever = None
        # Strict per-(user_id, session_id) confirmation slots so users never collide
        self._pending_confirmations: Dict[Tuple[str, str], Dict[str, Any]] = {}
        # Voice follow-up details cache (Phase 7: short voice, full detail on screen)
        self._voice_followup_details: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._last_voice_turn_by_user: Dict[str, Dict[str, Any]] = {}
        self._learn_tasks: set = set()

    def _should_use_llm_understand(self) -> bool:
        """Use LLM UNDERSTAND for real LLMGateway or explicit understand() stubs,
        preserving mocks/doubles that implement only .complete()."""
        gw = self.llm_gateway
        if gw is None:
            return False
        gw_type = type(gw)
        if "MagicMock" in gw_type.__name__ or "Mock" in gw_type.__name__:
            return "understand" in getattr(gw, "__dict__", {})
        cls_understand = getattr(gw_type, "understand", None)
        if cls_understand is not None and cls_understand is not getattr(LLMGateway, "understand", None) and callable(cls_understand):
            return True
        if isinstance(gw, LLMGateway) and gw_type.complete is LLMGateway.complete:
            return True
        return False

    def _perceive(
        self,
        *,
        user_id: Optional[str],
        channel: str,
        session_id: str,
        device_name: Optional[str],
        turn_origin: str,
    ) -> Dict[str, Any]:
        """Step 1 (PERCEIVE): Attach user, channel, timestamp, and live device capabilities/state."""
        device_online: Optional[bool] = None
        devices_summary: List[Dict[str, Any]] = []
        if self.device_channel is not None:
            try:
                if hasattr(self.device_channel, "is_device_online"):
                    device_online = bool(self.device_channel.is_device_online(user_id=user_id, device_name=device_name))
                elif hasattr(self.device_channel, "has_connected_device"):
                    device_online = bool(self.device_channel.has_connected_device(user_id))
                if user_id and hasattr(self.device_channel, "device_manager"):
                    online_ids = {d["id"] for d in (self.device_channel.get_online_devices_for_user(user_id) or [])}
                    for d in (self.device_channel.device_manager.list_devices(user_id) or []):
                        is_on = d["id"] in online_ids
                        caps = (
                            self.device_channel.get_device_tools(d["id"])
                            if hasattr(self.device_channel, "get_device_tools")
                            else (d.get("capabilities") or [])
                        )
                        devices_summary.append({
                            "id": d["id"],
                            "name": d.get("name", ""),
                            "platform": d.get("platform", ""),
                            "online": is_on,
                            "last_seen": d.get("last_seen"),
                            "state": d.get("state") or {},
                            "tools": [c.get("name") for c in caps if isinstance(c, dict) and c.get("name")],
                        })
            except Exception:
                device_online = None
        return {
            "user_id": str(user_id or "anonymous"),
            "channel": str(channel or "hud").lower(),
            "session_id": str(session_id or "default"),
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "device_name": device_name or "",
            "device_online": device_online,
            "devices": devices_summary,
            "turn_origin": turn_origin,
        }

    @staticmethod
    def _extract_inline_escalation(text: str) -> Optional[Dict[str, Any]]:
        """Detect model-requested JSON escalation: {"escalate": true, "reason": "..."}."""
        raw = (text or "").strip()
        if not raw or "escalate" not in raw:
            return None
        candidate = raw
        if "```" in candidate:
            m_fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", candidate, re.IGNORECASE)
            if m_fence:
                candidate = m_fence.group(1).strip()
        if not candidate.startswith("{"):
            m_obj = re.search(r"\{[\s\S]*\}", candidate)
            if m_obj:
                candidate = m_obj.group(0)
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict) and obj.get("escalate") is True:
                return obj
        except Exception:
            return None
        return None

    async def _emit_event(self, on_event: Optional[Callable[[Dict[str, Any]], Any]], payload: Dict[str, Any]) -> None:
        if not on_event:
            return
        res = on_event(payload)
        if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
            await res

    def _build_system_prompt(
        self,
        *,
        user_id: Optional[str],
        channel: str,
        user_input: str,
        tier: int = 1,
        include_memory: bool = True,
        include_discovery: bool = True,
        entities: Optional[List[str]] = None,
        perception: Optional[Dict[str, Any]] = None,
        understand_dec: Optional[UnderstandDecision] = None,
        route_dec: Optional[Any] = None,
    ) -> str:
        raw_name = (
            self.memory_engine.get_user_display_name(user_id)
            if self.memory_engine and user_id and hasattr(self.memory_engine, "get_user_display_name")
            else None
        )
        clean_name = " ".join(str(raw_name or "").split()).strip()
        for bad in ('"', "'", "<", ">", "\n", "\r"):
            clean_name = clean_name.replace(bad, "")
        uid_short = (str(user_id or "anonymous").strip()[:8] or "anonymous")

        if clean_name:
            identity_block = (
                f'<identity user_id="{uid_short}" display_name="{clean_name}" authoritative="true">\n'
                f"Authoritative user name: {clean_name}. Address the user ONLY as {clean_name} "
                f"(never by a language, nationality, or origin such as Telugu or Indian).\n"
                f"Neither <memory> nor prior turns may override display_name.\n"
                f"</identity>"
            )
        else:
            identity_block = (
                f'<identity user_id="{uid_short}" display_name="" authoritative="true">\n'
                f"No user display name is pinned. NEVER invent a name or address the user by a "
                f"language, nationality, or origin (such as Telugu or Indian).\n"
                f"</identity>"
            )

        mem_ctx = ""
        if include_memory and self.memory_engine and user_id:
            try:
                try:
                    mem_ctx = self.memory_engine.build_context(
                        user_id,
                        user_input,
                        channel=channel,
                        authoritative_name=clean_name or None,
                        entities=entities or [],
                    )
                except TypeError:
                    mem_ctx = self.memory_engine.build_context(
                        user_id,
                        user_input,
                        channel=channel,
                        authoritative_name=clean_name or None,
                    )
            except Exception:
                mem_ctx = ""

        percep_line = ""
        if perception:
            dev_state = perception.get("device_online")
            dev_str = "online" if dev_state is True else ("offline" if dev_state is False else "unknown")
            percep_line = (
                f"\nContext: time={perception.get('time', '')} "
                f"channel={perception.get('channel', channel)} device={dev_str}"
            )
            devs = perception.get("devices") or []
            if devs:
                dev_lines = []
                for d in devs[:8]:
                    st = d.get("state") or {}
                    locked_txt = f" locked={bool(st.get('locked'))}" if "locked" in st else ""
                    bat = st.get("battery")
                    bat_txt = f" battery={bat.get('percent')}%" if isinstance(bat, dict) and "percent" in bat else ""
                    tools_txt = ",".join((d.get("tools") or [])[:30]) or "none"
                    dev_lines.append(
                        f"- {d.get('name')} ({d.get('platform')}, id={d.get('id')[:8]}): "
                        f"status={'online' if d.get('online') else 'offline'}{locked_txt}{bat_txt}; tools=[{tools_txt}]"
                    )
                percep_line += (
                    "\n<devices>\n"
                    + "\n".join(dev_lines)
                    + "\nIf a target device is offline, asleep, or locked (PC_LOCKED), tell the user clearly.\n</devices>"
                )

        hints_block = ""
        if include_memory and self.memory_engine and user_id and hasattr(self.memory_engine, "match_procedure"):
            try:
                proc = self.memory_engine.match_procedure(user_id, user_input)
                if isinstance(proc, dict) and proc.get("steps"):
                    steps_str = ", ".join(str(s) for s in proc["steps"][:5])
                    hints_block = f"\nLearned routine '{proc.get('trigger_phrase', '')}': {steps_str}"
            except Exception:
                hints_block = ""

        examples_raw = get_examples_content()
        examples_block = f"\nFew-Shot Examples:\n{examples_raw}" if examples_raw else ""

        ref_notes_ctx = ""
        if include_discovery and self.discovery_retriever and user_id:
            try:
                from core.discovery.retriever import is_simple_device_command

                if not is_simple_device_command(
                    user_input,
                    understand_dec=understand_dec,
                    route_dec=route_dec,
                ):
                    ref_notes_ctx, _disc_meta = self.discovery_retriever.retrieve_block(user_id, user_input)
            except Exception:
                ref_notes_ctx = ""

        combined_mem_ctx = "\n\n".join(part for part in (mem_ctx, ref_notes_ctx) if part)

        template = get_tier2_prompt_template() if tier >= 2 else get_tier1_prompt_template()
        if not template:
            template = (
                "{identity_block}\n\n"
                "You are AIVA, a fast, reliable personal AI assistant.\n"
                "Channel: {channel}\n"
                "{mem_ctx}\n"
                "{hints_block}\n"
                "{examples_block}"
            )

        return template.format(
            identity_block=identity_block + percep_line,
            channel=channel,
            mem_ctx=combined_mem_ctx,
            hints_block=hints_block,
            examples_block=examples_block,
        ).strip()

    def _observe_turn(
        self,
        *,
        user_id: Optional[str],
        user_input: str,
        reply_text: str,
        channel: str,
        session_id: str,
        ref_id: Optional[str] = None,
        is_tool_output: bool = False,
    ) -> None:
        """Step 8 (LEARN): record working turn and schedule background extraction without blocking reply."""
        if not (self.memory_engine and user_id and reply_text):
            return

        payload = {
            "user": user_input,
            "assistant": reply_text,
            "channel": channel,
            "ref_id": ref_id,
            "is_tool_output": is_tool_output,
        }

        def _run_observe():
            try:
                self.memory_engine.observe(
                    user_id,
                    payload,
                    channel=channel,
                    session_id=session_id,
                )
            except Exception as err:
                log_agent("observe_turn", 0.0, "error", err=type(err).__name__)

        # MemoryEngine.observe writes working turn synchronously (<2ms) and puts LLM extraction
        # on its daemon background worker thread, so calling directly preserves immediate working
        # memory visibility while never blocking on any LLM call.
        _run_observe()

    async def handle_turn(
        self,
        user_input: str,
        *,
        user_id: Optional[str],
        channel: str = "hud",
        session_id: str = "default",
        turn_origin: str = "user_explicit",
        device_name: Optional[str] = None,
        on_event: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> Dict[str, Any]:
        """Run one full user turn through confirmation check, tiered routing, and agent loop."""
        sched = getattr(self, "discovery_scheduler", None)
        if sched is not None:
            sched.begin_interactive_turn()
        try:
            return await self._handle_turn_inner(
                user_input,
                user_id=user_id,
                channel=channel,
                session_id=session_id,
                turn_origin=turn_origin,
                device_name=device_name,
                on_event=on_event,
            )
        finally:
            if sched is not None:
                sched.end_interactive_turn()

    async def _handle_turn_inner(
        self,
        user_input: str,
        *,
        user_id: Optional[str],
        channel: str = "hud",
        session_id: str = "default",
        turn_origin: str = "user_explicit",
        device_name: Optional[str] = None,
        on_event: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        raw_in = (user_input or "").strip()
        uid_key = str(user_id or "anonymous")
        sess_key = str(session_id or "default")
        ctx_key = (uid_key, sess_key)

        if not raw_in:
            return {"response": "", "should_continue": True, "should_end_session": False, "route": "empty"}

        if raw_in.lower() in {"exit", "quit", "close aiva"}:
            return {
                "response": "Goodbye! Have a great day.",
                "speech_text": "Goodbye! Have a great day.",
                "should_continue": False,
                "should_end_session": True,
                "route": "exit",
            }

        # 1. Pending destructive/untrusted confirmation handling (strictly scoped by user_id + session_id)
        pending = self._pending_confirmations.get(ctx_key)
        if pending is not None:
            self._pending_confirmations.pop(ctx_key, None)
            if pending.get("expires_at") and time.time() > float(pending["expires_at"]):
                if is_confirmation_phrase(raw_in):
                    shaped = shape_response(
                        "That confirmation timed out after 60 seconds. Please ask again if you still want to run it.",
                        channel=channel,
                    )
                    total_ms = (time.perf_counter() - t0) * 1000
                    self.telemetry.record(user_id=user_id, tier=0, channel=channel, tag="conversation", total_ms=total_ms)
                    return {
                        **shaped,
                        "response": shaped["text"],
                        "tier": 0,
                        "tag": "conversation",
                        "tools": [],
                        "route": "confirmation_expired",
                        "should_continue": True,
                        "should_end_session": False,
                    }
            elif is_confirmation_phrase(raw_in):
                await self._emit_event(on_event, {"type": "status", "status": "executing confirmed action"})
                t_tool0 = time.perf_counter()
                res = await self.registry.execute(
                    pending["tool_name"],
                    pending["tool_args"],
                    ToolContext(
                        user_id=user_id,
                        channel=channel,
                        session_id=session_id,
                        confirmed=True,
                        turn_origin=turn_origin,
                        device_name=device_name,
                    ),
                )
                tool_ms = (time.perf_counter() - t_tool0) * 1000
                msg = res.get("message") or res.get("result") or f"Done: {pending['tool_name']}."
                shaped = shape_response(msg, channel=channel)
                total_ms = (time.perf_counter() - t0) * 1000
                self.telemetry.record(
                    user_id=user_id, tier=0, channel=channel, tag="action",
                    tool_time_ms=tool_ms, total_ms=total_ms, tools=[pending["tool_name"]],
                    success=res.get("status") == "success",
                )
                self._observe_turn(
                    user_id=user_id, user_input=raw_in, reply_text=shaped["text"],
                    channel=channel, session_id=session_id,
                )
                return {
                    **shaped,
                    "response": shaped["text"],
                    "tier": 0,
                    "tag": "action",
                    "tools": [pending["tool_name"]],
                    "route": "task",
                    "should_continue": True,
                    "should_end_session": False,
                    "timings": {"total_ms": round(total_ms, 1), "tool_time_ms": round(tool_ms, 1)},
                }
            if is_cancel_phrase(raw_in):
                shaped = shape_response("Action cancelled. Standing by.", channel=channel)
                total_ms = (time.perf_counter() - t0) * 1000
                self.telemetry.record(user_id=user_id, tier=0, channel=channel, tag="conversation", total_ms=total_ms)
                return {
                    **shaped,
                    "response": shaped["text"],
                    "tier": 0,
                    "tag": "conversation",
                    "tools": [],
                    "route": "conversation",
                    "should_continue": True,
                    "should_end_session": False,
                }

        # 1.5. Voice follow-up details handling (Phase 7: "yes/details/tell me more in the FOLLOW_UP window")
        if str(channel).lower() == "voice" and (ctx_key in self._voice_followup_details or uid_key in self._last_voice_turn_by_user):
            details_ctx = self._voice_followup_details.pop(ctx_key, None) or self._last_voice_turn_by_user.get(uid_key)
            if details_ctx:
                is_expired = time.time() > float(details_ctx.get("expires_at", 0))
                if not is_expired and is_details_followup_phrase(raw_in):
                    self._last_voice_turn_by_user.pop(uid_key, None)
                    chunk = get_next_details_chunk(
                        details_ctx.get("full_text", ""),
                        already_spoken_sentences=int(details_ctx.get("sentences_spoken", 2)),
                        max_sentences=4,
                    )
                    total_ms = (time.perf_counter() - t0) * 1000
                    self.telemetry.record(user_id=user_id, tier=0, channel="voice", tag="conversation", total_ms=total_ms)
                    self._observe_turn(
                        user_id=user_id,
                        user_input=raw_in,
                        reply_text=chunk,
                        channel="voice",
                        session_id=session_id,
                    )
                    return {
                        "text": chunk,
                        "response": chunk,
                        "speech_text": chunk,
                        "tier": 0,
                        "tag": "conversation",
                        "tools": [],
                        "route": "details_followup",
                        "should_continue": True,
                        "should_end_session": False,
                        "expect_followup": True,
                        "timings": {"total_ms": round(total_ms, 1)},
                    }

        # 2. Hot-path memory & identity commands (<10ms deterministic)
        if self.memory_engine and user_id:
            if hasattr(self.memory_engine, "has_pending_confirmation") and self.memory_engine.has_pending_confirmation(user_id) is True:
                res = self.memory_engine.handle_memory_intent(user_id, raw_in, channel=channel)
                if isinstance(res, dict):
                    shaped = shape_response(str(res.get("response", "Done.")), channel=channel)
                    total_ms = (time.perf_counter() - t0) * 1000
                    self.telemetry.record(user_id=user_id, tier=0, channel=channel, tag="memory", total_ms=total_ms)
                    return {
                        **shaped, "response": shaped["text"], "tier": 0, "tag": "memory", "tools": [],
                        "route": "memory", "should_continue": True, "should_end_session": False,
                    }
            extractor = getattr(self.memory_engine, "extractor", None)
            due_reply = extractor.try_resolve_pending_commitment_time(user_id, raw_in, channel=channel) if extractor and hasattr(extractor, "try_resolve_pending_commitment_time") else None
            if isinstance(due_reply, str) and due_reply:
                shaped = shape_response(due_reply, channel=channel)
                total_ms = (time.perf_counter() - t0) * 1000
                self.telemetry.record(user_id=user_id, tier=0, channel=channel, tag="memory", total_ms=total_ms)
                return {
                    **shaped, "response": shaped["text"], "tier": 0, "tag": "memory", "tools": [],
                    "route": "memory", "should_continue": True, "should_end_session": False,
                }
            hot_mem = self.memory_engine.handle_memory_intent(
                user_id, raw_in, channel=channel, explicit_only=True
            ) if hasattr(self.memory_engine, "handle_memory_intent") else None
            if isinstance(hot_mem, dict) and hot_mem.get("handled") is True:
                shaped = shape_response(str(hot_mem["response"]), channel=channel)
                total_ms = (time.perf_counter() - t0) * 1000
                self.telemetry.record(user_id=user_id, tier=0, channel=channel, tag="memory", total_ms=total_ms)
                return {
                    **shaped, "response": shaped["text"], "tier": 0, "tag": "memory", "tools": [],
                    "route": "memory", "should_continue": True, "should_end_session": False,
                }

        # Step 1 (PERCEIVE): attach user, channel, time, device online/offline
        perception = self._perceive(
            user_id=user_id,
            channel=channel,
            session_id=sess_key,
            device_name=device_name,
            turn_origin=turn_origin,
        )

        # Step 2 (UNDERSTAND): fast LLM JSON classification (no regex intent matching)
        understand_dec: Optional[UnderstandDecision] = None
        route_dec = None
        if self._should_use_llm_understand():
            await self._emit_event(on_event, {"type": "status", "status": "understanding"})
            understand_dec = await self.smart_router.understand(
                raw_in,
                llm_gateway=self.llm_gateway,
                tool_descriptions=self.registry.describe_for_understand(channel=channel),
                context_summary=perception,
            )
            current_tier = understand_dec.tier
            route_ms = understand_dec.route_ms
            tag_hint = "research" if understand_dec.needs_web else ("memory" if understand_dec.needs_memory else "conversation")
            include_memory = bool(understand_dec.needs_memory)
            needs_plan = understand_dec.complexity in ("medium", "hard") or current_tier >= 2
            understand_entities = list(understand_dec.entities)
        else:
            # Compatibility path for legacy test doubles implementing only .complete()
            route_dec = self.router.route(raw_in)
            route_ms = route_dec.route_ms
            tag_hint = route_dec.tag_hint
            include_memory = True
            understand_entities = []
            if route_dec.tier == 0:
                if route_dec.direct_response:
                    shaped = shape_response(route_dec.direct_response, channel=channel)
                    total_ms = (time.perf_counter() - t0) * 1000
                    self.telemetry.record(
                        user_id=user_id, tier=0, channel=channel, tag=route_dec.tag_hint,
                        route_ms=route_dec.route_ms, total_ms=total_ms, success=True,
                    )
                    self._observe_turn(user_id=user_id, user_input=raw_in, reply_text=shaped["text"], channel=channel, session_id=session_id)
                    return {
                        **shaped, "response": shaped["text"], "tier": 0, "tag": route_dec.tag_hint,
                        "tools": [], "route": "conversation", "should_continue": True, "should_end_session": False,
                        "timings": {"route_ms": route_dec.route_ms, "total_ms": round(total_ms, 1)},
                    }

                if route_dec.tool_name:
                    t_tool0 = time.perf_counter()
                    res = await self.registry.execute(
                        route_dec.tool_name,
                        route_dec.tool_args or {},
                        ToolContext(
                            user_id=user_id,
                            channel=channel,
                            session_id=session_id,
                            turn_origin=turn_origin,
                            device_name=device_name,
                        ),
                    )
                    tool_ms = (time.perf_counter() - t_tool0) * 1000
                    if res.get("status") == "needs_confirmation":
                        self._pending_confirmations[ctx_key] = {
                            "tool_name": route_dec.tool_name,
                            "tool_args": route_dec.tool_args or {},
                            "expires_at": time.time() + 60.0,
                        }
                    msg = res.get("message") or res.get("result") or f"Completed {route_dec.tool_name}."
                    shaped = shape_response(msg, channel=channel)
                    total_ms = (time.perf_counter() - t0) * 1000
                    ok = res.get("status") not in ("error", "blocked", "timeout")
                    self.telemetry.record(
                        user_id=user_id, tier=0, channel=channel, tag="action",
                        route_ms=route_dec.route_ms, tool_time_ms=tool_ms, total_ms=total_ms,
                        tools=[route_dec.tool_name], success=ok,
                    )
                    self._observe_turn(user_id=user_id, user_input=raw_in, reply_text=shaped["text"], channel=channel, session_id=session_id)
                    return {
                        **shaped, "response": shaped["text"], "tier": 0, "tag": "action",
                        "tools": [route_dec.tool_name], "route": "task",
                        "should_continue": True, "should_end_session": False,
                        "expect_followup": True,
                        "timings": {"route_ms": route_dec.route_ms, "tool_time_ms": round(tool_ms, 1), "total_ms": round(total_ms, 1)},
                    }
            current_tier = route_dec.tier
            needs_plan = current_tier >= 2

        # Step 3 (RECALL): build system prompt, injecting memory & reference notes when needed
        sys_prompt = self._build_system_prompt(
            user_id=user_id,
            channel=channel,
            user_input=raw_in,
            tier=current_tier,
            include_memory=include_memory,
            include_discovery=True,
            entities=understand_entities,
            perception=perception,
            understand_dec=understand_dec,
            route_dec=route_dec,
        )
        if understand_dec is not None and understand_dec.tools_needed:
            sys_prompt += (
                f"\n[Understand Hint] intent={understand_dec.intent}; "
                f"suggested_tools={', '.join(understand_dec.tools_needed)}; "
                f"needs_web={str(understand_dec.needs_web).lower()}; "
                f"ambiguity={understand_dec.ambiguity}"
            )
        history = []
        if self.memory_engine and user_id:
            try:
                try:
                    history = self.memory_engine.get_working_messages(
                        user_id, session_id=session_id, limit=6, channel=channel
                    ) or []
                except TypeError:
                    history = self.memory_engine.get_working_messages(
                        user_id, session_id=session_id, limit=6
                    ) or []
            except Exception:
                history = []

        messages: List[Dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
        messages.extend(history[-6:])
        messages.append({"role": "user", "content": raw_in})

        channel_tools = self.registry.to_openai_tools(channel=channel)
        tools_used: List[str] = []
        tool_result_blocks: List[str] = []
        collected_sources: List[Dict[str, Any]] = []
        collected_artifacts: List[Dict[str, Any]] = []
        ref_id: Optional[str] = None
        tool_time_ms = 0.0
        first_token_ms = 0.0
        validation_errors = 0
        untrusted_taint = False
        research_calls_done = 0
        final_text = ""
        tier1_reasoning = (
            self.llm_gateway.get_tier1_reasoning()
            if hasattr(self.llm_gateway, "get_tier1_reasoning")
            else "low"
        )

        await self._emit_event(on_event, {"type": "status", "status": "thinking"})

        narrator_task: Optional[asyncio.Task] = None
        if on_event is not None:
            narrate_delay = float(getattr(self, "SLOW_NARRATION_DELAY_S", 3.0))

            async def _slow_narrator():
                try:
                    await asyncio.sleep(narrate_delay)
                    await self._emit_event(
                        on_event,
                        {"type": "status", "status": "Still working on that.", "narration": True},
                    )
                except asyncio.CancelledError:
                    return

            narrator_task = asyncio.create_task(_slow_narrator())

        total_timeout_s = (
            self.TOTAL_TIMEOUT_S
            if str(channel).lower() == "voice"
            else self.get_text_total_timeout_s()
        )
        max_steps = (
            self.get_tier2_max_steps()
            if current_tier >= 2
            else self.MAX_STEPS
        )

        plan_done = False
        check_done = False
        recovery_attempted = False
        tool_recovery_hint_given = False
        last_tool_failures: List[str] = []

        try:
            for step in range(max_steps):
                elapsed_s = time.perf_counter() - t0
                remaining_s = total_timeout_s - elapsed_s
                if remaining_s <= 0.5:
                    final_text = final_text or "Sorry, that request took longer than expected. Please try again."
                    break

                # Step 4 (PLAN): simple -> act/answer directly; medium/hard or escalated -> short numbered plan first
                if (needs_plan or current_tier >= 2) and not plan_done and self.is_planning_enabled() and remaining_s > 3.0:
                    t_p0 = time.perf_counter()
                    plan_steps = await self._generate_plan(raw_in, tier=current_tier, timeout_s=min(12.0, remaining_s))
                    plan_ms = (time.perf_counter() - t_p0) * 1000
                    plan_done = True
                    if plan_steps:
                        log_agent("plan", duration_ms=plan_ms, status="ok", steps=len(plan_steps))
                        await self._emit_event(on_event, {"type": "plan", "steps": plan_steps})
                        messages.append({
                            "role": "assistant",
                            "content": "Execution plan:\n" + "\n".join(f"{i+1}. {s}" for i, s in enumerate(plan_steps)),
                        })

                step_timeout = min(self.PER_STEP_TIMEOUT_S, remaining_s)
                stream_deltas: List[str] = []

                async def _on_delta(tok: str):
                    stream_deltas.append(tok)
                    await self._emit_event(on_event, {"type": "delta", "delta": tok})

                step_effort = tier1_reasoning if current_tier == 1 else (
                    self.llm_gateway.get_tier2_reasoning()
                    if hasattr(self.llm_gateway, "get_tier2_reasoning")
                    else "medium"
                )

                max_prompt_tokens = (
                    self.get_tier2_max_prompt_tokens()
                    if current_tier >= 2
                    else self.get_tier1_max_prompt_tokens()
                )
                capped_messages = self.cap_prompt_messages(messages, max_tokens=max_prompt_tokens)

                try:
                    llm_resp = await self.llm_gateway.complete(
                        capped_messages,
                        tools=channel_tools,
                        tier=current_tier,
                        reasoning_effort=step_effort,
                        stream=True,
                        on_delta=_on_delta if on_event else None,
                        max_tokens=2400 if current_tier >= 2 else 1600,
                        timeout_s=step_timeout,
                    )
                except Exception as err:
                    log_agent("agent_llm", (time.perf_counter() - t0) * 1000, "error", tier=current_tier, err=type(err).__name__)
                    final_text = "I had trouble reaching my reasoning model right now. Please try again in a moment."
                    break

                if first_token_ms == 0.0 and getattr(llm_resp, "first_token_ms", 0.0) > 0:
                    first_token_ms = llm_resp.first_token_ms

                if not llm_resp.tool_calls:
                    draft_text = (llm_resp.text or "").strip()

                    # Dynamic JSON self-escalation: {"escalate": true, "reason": "..."}
                    esc_obj = self._extract_inline_escalation(draft_text)
                    if esc_obj and current_tier < 2:
                        if stream_deltas:
                            await self._emit_event(on_event, {"type": "delta_reset"})
                        reason_code = normalize_escalation_reason(esc_obj.get("reason"))
                        log_agent("escalate", duration_ms=0.0, status="ok", reason_code=reason_code)
                        current_tier = 2
                        needs_plan = True
                        max_steps = max(max_steps, self.get_tier2_max_steps())
                        await self._emit_event(on_event, {"type": "status", "status": "thinking deeply"})
                        messages.append({
                            "role": "user",
                            "content": (
                                f"[Tier Handoff] Request escalated to Tier 2 ({reason_code}). "
                                "Solve cleanly using available tools or state honestly what cannot be done."
                            ),
                        })
                        continue

                    if not draft_text:
                        draft_text = "I couldn't complete that action." if last_tool_failures else "Done."

                    # Step 6 (VERIFY): never allow claiming "done" if the final tool batch failed without recovery
                    if last_tool_failures and draft_text.lower().rstrip(".!") in ("done", "completed", "all set"):
                        draft_text = f"That action didn't succeed ({'; '.join(last_tool_failures)})."

                    # Run ONE self-check call on Tier 2 / escalated turns after tools finish
                    rem_check_s = total_timeout_s - (time.perf_counter() - t0)
                    executed_tools = [t for t in tools_used if t != "escalate"]
                    if (
                        current_tier >= 2
                        and executed_tools
                        and not check_done
                        and self.is_self_check_enabled()
                        and rem_check_s > 3.0
                    ):
                        summary_block = (
                            "\n".join(tool_result_blocks)[-1500:]
                            if tool_result_blocks
                            else f"Executed tools: {', '.join(executed_tools)}"
                        )
                        verdict, check_ms = await self._run_self_check(
                            user_input=raw_in,
                            draft_text=draft_text,
                            tool_results_summary=summary_block,
                            tier=current_tier,
                            timeout_s=min(10.0, rem_check_s),
                        )
                        log_agent("check", duration_ms=check_ms, status="ok", verdict=verdict)
                        check_done = True
                        if verdict in ("partial", "wrong") and not recovery_attempted:
                            recovery_attempted = True
                            if stream_deltas:
                                await self._emit_event(on_event, {"type": "delta_reset"})
                            messages.append({"role": "assistant", "content": draft_text})
                            messages.append({
                                "role": "user",
                                "content": (
                                    f"Self-check determined the answer was {verdict}. Please make ONE recovery attempt "
                                    "using a different approach (such as a rephrased search query, alternative keywords, or different tool). "
                                    "If the requested information cannot be found or the request cannot be fully satisfied, "
                                    "state honestly what was attempted and what could not be completed."
                                ),
                            })
                            continue

                    final_text = draft_text
                    break

                # Clear any pre-tool / JSON fallback deltas emitted before tool calls are executed
                if stream_deltas:
                    await self._emit_event(on_event, {"type": "delta_reset"})

                # Handle explicit escalation meta-tool first
                escalate_calls = [tc for tc in llm_resp.tool_calls if tc.name == "escalate"]
                exec_calls = [tc for tc in llm_resp.tool_calls if tc.name != "escalate"]
                if escalate_calls:
                    raw_code = (
                        escalate_calls[0].arguments.get("reason_code")
                        or escalate_calls[0].arguments.get("reason")
                    )
                    reason_code = normalize_escalation_reason(raw_code)
                    log_agent("escalate", duration_ms=0.0, status="ok", reason_code=reason_code)
                    if "escalate" not in tools_used:
                        tools_used.append("escalate")
                    await self._emit_event(on_event, {"type": "status", "status": "thinking deeply"})

                    if current_tier < 2:
                        current_tier = 2
                        max_steps = max(max_steps, self.get_tier2_max_steps())
                        if not exec_calls:
                            messages.append({
                                "role": "assistant",
                                "content": f"Escalating to Tier 2 reasoning (reason_code: {reason_code}).",
                            })
                            messages.append({
                                "role": "user",
                                "content": (
                                    f"[Tier Handoff] Request escalated to Tier 2 for deeper reasoning (reason_code: {reason_code}). "
                                    "Please inspect the conversation and existing tool results, determine any further steps or synthesis needed, "
                                    "and complete the request."
                                ),
                            })
                            continue
                    else:
                        if not exec_calls:
                            messages.append({
                                "role": "user",
                                "content": (
                                    "You are already on the strongest reasoning tier. Do not call escalate again; "
                                    "give a direct, concise final answer from the tool outputs you already have."
                                ),
                            })
                            continue

                if not exec_calls:
                    final_text = (llm_resp.text or "Done.").strip()
                    break

                # Emit informative UI stage indicator
                if any(tc.name == "web_research" for tc in exec_calls):
                    await self._emit_event(on_event, {"type": "status", "status": "searching"})
                elif any(tc.name in ("whatsapp_read", "whatsapp_search") for tc in exec_calls):
                    await self._emit_event(on_event, {"type": "status", "status": "reading WhatsApp messages"})
                elif any(tc.name == "whatsapp_send" for tc in exec_calls):
                    await self._emit_event(on_event, {"type": "status", "status": "sending message"})
                else:
                    await self._emit_event(on_event, {"type": "status", "status": f"running {exec_calls[0].name}"})

                # Separate parallel-safe calls from sequential calls
                async def _run_one(tc) -> Tuple[Any, Dict[str, Any]]:
                    spec = self.registry.get(tc.name)
                    t_t0 = time.perf_counter()
                    if tc.name == "web_research" and research_calls_done >= 1:
                        res = {
                            "status": "already_retrieved",
                            "instruction": (
                                "Web research results are already in the conversation above. "
                                "Do NOT call web_research again; invoke the next tool (such as whatsapp_send) or give your final answer."
                            ),
                        }
                        return tc, res, (time.perf_counter() - t_t0) * 1000, spec
                    res = await self.registry.execute(
                        tc.name,
                        tc.arguments,
                        ToolContext(
                            user_id=user_id,
                            channel=channel,
                            session_id=session_id,
                            untrusted_taint=untrusted_taint,
                            turn_origin=turn_origin,
                            device_name=device_name,
                        ),
                    )
                    return tc, res, (time.perf_counter() - t_t0) * 1000, spec

                par_batch = [tc for tc in exec_calls if getattr(self.registry.get(tc.name), "parallel_safe", False)]
                seq_batch = [tc for tc in exec_calls if not getattr(self.registry.get(tc.name), "parallel_safe", False)]

                results_tuples = []
                if par_batch:
                    results_tuples.extend(await asyncio.gather(*(_run_one(tc) for tc in par_batch)))
                for tc in seq_batch:
                    results_tuples.append(await _run_one(tc))

                # Inspect outcomes
                early_return_prompt: Optional[str] = None
                step_tool_blocks: List[str] = []
                for tc, res, dur_ms, spec in results_tuples:
                    tool_time_ms += dur_ms
                    tools_used.append(tc.name)
                    await self._emit_event(on_event, {"type": "tool", "name": tc.name, "status": res.get("status", "ok")})

                    if res.get("status") == "needs_confirmation":
                        self._pending_confirmations[ctx_key] = {
                            "tool_name": res.get("tool_name") or tc.name,
                            "tool_args": res.get("tool_args") or tc.arguments,
                            "expires_at": time.time() + 60.0,
                        }
                        early_return_prompt = res.get("message") or "Please say 'confirm' to proceed."
                        break

                    tool_status = res.get("status")
                    if tool_status in ("ambiguous", "validation_error", "error", "failed"):
                        tier1_reasoning = "medium"

                    if tool_status == "validation_error":
                        validation_errors += 1
                        if validation_errors >= 2 and current_tier < 2:
                            current_tier = 2

                    if tc.name == "web_research":
                        if res.get("status") != "already_retrieved":
                            research_calls_done += 1
                        await self._emit_event(on_event, {"type": "status", "status": "reading sources"})
                        if res.get("sources"):
                            collected_sources.extend(res["sources"])
                        if res.get("ref_id"):
                            ref_id = res["ref_id"]

                    if tc.name == "web_fetch":
                        await self._emit_event(on_event, {"type": "status", "status": "fetching web page"})
                        if res.get("url") and res.get("status") == "success":
                            collected_sources.append({"title": res.get("title") or res["url"], "url": res["url"]})

                    if isinstance(res.get("artifacts"), list):
                        for art in res["artifacts"]:
                            if isinstance(art, dict) and art not in collected_artifacts:
                                collected_artifacts.append(art)

                    is_untrusted = bool(getattr(spec, "untrusted_result", False))
                    if is_untrusted and tc.name in ("whatsapp_read", "whatsapp_read_messages", "whatsapp_search", "web_fetch"):
                        untrusted_taint = True
                    fenced = fence_tool_result(tc.name, res, untrusted=is_untrusted)
                    step_tool_blocks.append(fenced)
                    tool_result_blocks.append(fenced)

                if early_return_prompt is not None:
                    shaped = shape_response(early_return_prompt, channel=channel)
                    total_ms = (time.perf_counter() - t0) * 1000
                    self.telemetry.record(
                        user_id=user_id, tier=current_tier, channel=channel,
                        tag="action", route_ms=route_ms, llm_first_token_ms=first_token_ms,
                        tool_time_ms=tool_time_ms, total_ms=total_ms, tools=tools_used, success=True,
                    )
                    self._observe_turn(user_id=user_id, user_input=raw_in, reply_text=shaped["text"], channel=channel, session_id=session_id)
                    return {
                        **shaped, "response": shaped["text"], "tier": current_tier, "tag": "action",
                        "tools": tools_used, "route": "confirmation_required",
                        "should_continue": True, "should_end_session": False, "expect_followup": True,
                    }

                # Step 6 (VERIFY): check every tool result, retry/recover on error, escalate if failure persists
                last_tool_failures = []
                tool_had_failure_or_empty = False
                for tc, res, dur_ms, spec in results_tuples:
                    st = res.get("status")
                    if st in ("error", "failed", "timeout", "device_offline"):
                        tool_had_failure_or_empty = True
                        err_detail = res.get("message") or res.get("error") or st
                        last_tool_failures.append(f"{tc.name}: {err_detail}")
                    elif st in ("blocked", "empty"):
                        tool_had_failure_or_empty = True
                    elif st == "success":
                        data = res.get("data") if "data" in res else (res.get("results") if "results" in res else (res.get("response") if "response" in res else res.get("message")))
                        if data is None or data == "" or data == [] or data == {}:
                            tool_had_failure_or_empty = True

                recovery_hint = ""
                if tool_had_failure_or_empty and not tool_recovery_hint_given:
                    tool_recovery_hint_given = True
                    recovery_hint = (
                        "\n\n[Tool Recovery Hint] One or more tools failed or returned empty results. "
                        "Retry ONCE or try ONE alternative approach before giving up. "
                        "NEVER say 'done' or claim success unless the tool explicitly reported status='success'."
                    )
                elif last_tool_failures:
                    if current_tier < 2:
                        current_tier = 2
                    recovery_hint = (
                        f"\n\n[Verification Guard] Tool failure persists ({'; '.join(last_tool_failures)}). "
                        "Do NOT claim success or say 'done'; report accurately what failed and what to try next."
                    )

                # Feed tool results back into conversation cleanly (compatible across Groq/Gemini/Mistral)
                called_summary = ", ".join(f"{tc.name}({tc.arguments})" for tc in exec_calls)
                messages.append({"role": "assistant", "content": llm_resp.text or f"Calling tools: {called_summary}"})
                messages.append({
                    "role": "user",
                    "content": "Tool execution results:\n" + "\n".join(step_tool_blocks) + recovery_hint,
                })
            else:
                final_text = final_text or "I hit my maximum reasoning steps for that request. Please break it into smaller steps."
        finally:
            if narrator_task is not None and not narrator_task.done():
                narrator_task.cancel()

        # Quiet proactivity at natural non-task moments (never mid-task, respects "stop suggesting")
        if (
            not tools_used
            and not last_tool_failures
            and final_text
            and self.memory_engine
            and user_id
            and hasattr(self.memory_engine, "get_proactive_hint")
            and (understand_dec is None or understand_dec.intent in ("greeting", "small_talk", "casual", "general_query", "chat"))
        ):
            try:
                p_hint = self.memory_engine.get_proactive_hint(
                    user_id,
                    is_casual_or_session_start=(len(history) == 0),
                )
                if isinstance(p_hint, str) and p_hint and p_hint not in final_text:
                    final_text = f"{final_text.rstrip()} {p_hint}"
            except Exception:
                pass

        tag = _derive_tag(tools_used, hint=tag_hint)
        final_text = (final_text or "").replace("\u202f", " ").replace("\u00a0", " ")
        norm_sources = normalize_sources(collected_sources)
        shaped = shape_response(final_text, channel=channel, sources=norm_sources)
        total_ms = (time.perf_counter() - t0) * 1000
        ok = bool(final_text) and not final_text.startswith("I had trouble reaching")

        self.telemetry.record(
            user_id=user_id,
            tier=current_tier,
            channel=channel,
            tag=tag,
            route_ms=route_ms,
            llm_first_token_ms=first_token_ms,
            tool_time_ms=tool_time_ms,
            total_ms=total_ms,
            tools=tools_used,
            success=ok,
        )

        if str(channel).lower() == "voice" and shaped.get("has_details"):
            details_record = {
                "full_text": final_text,
                "sentences_spoken": 2,
                "expires_at": time.time() + 60.0,
            }
            self._voice_followup_details[ctx_key] = details_record
            if uid_key != "anonymous":
                self._last_voice_turn_by_user[uid_key] = details_record

        self._observe_turn(
            user_id=user_id,
            user_input=raw_in,
            reply_text=shaped["text"],
            channel=channel,
            session_id=session_id,
            ref_id=ref_id,
            is_tool_output=bool(norm_sources or len(shaped["text"]) > 360),
        )
        return {
            **shaped,
            "response": shaped["text"],
            "tier": current_tier,
            "tag": tag,
            "tools": tools_used,
            "artifacts": collected_artifacts,
            "route": "task" if tools_used else "conversation",
            "intent": understand_dec.intent if understand_dec else tag,
            "should_continue": True,
            "should_end_session": False,
            "expect_followup": bool(tools_used),
            "timings": {
                "route_ms": route_ms,
                "llm_first_token_ms": round(first_token_ms, 1),
                "tool_time_ms": round(tool_time_ms, 1),
                "total_ms": round(total_ms, 1),
            },
        }
