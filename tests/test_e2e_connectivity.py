"""Phase 7 End-to-End Multi-Device Connectivity Suite.

Simulates a Phone (controller) and a Windows PC (target) sharing an account across
real DatabaseService, AuthService, DeviceManager, DeviceChannel, ArtifactService,
AgentOrchestrator (with tool-calling + chained WhatsApp media), and Flask API routes,
plus a second account to verify strict cross-user isolation.
"""

import asyncio
import base64
import json
import os
import queue
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import aiva_server
from core.agent.llm_gateway import LLMResponse, LLMToolCall
from core.agent.orchestrator import AgentOrchestrator
from core.agent.tools.builtin import register_builtin_tools
from core.agent.tools.registry import ToolRegistry
from core.execution.capability_registry import CapabilityRegistry
from services.artifact_service import ArtifactService
from services.auth_service import AuthService
from services.database_service import DatabaseService
from services.device_channel import DeviceChannel
from services.device_manager import DeviceManager
from services.whatsapp_service import WhatsAppService


class _SimulatedDeviceSocket:
    """In-memory bidirectional WebSocket running real DeviceChannel.handle_ws_connection()."""

    def __init__(self, device_channel: DeviceChannel, device_token: str, responder=None, capabilities=None, state=None):
        self.dc = device_channel
        self.device_token = device_token
        self.responder = responder
        self.capabilities = capabilities
        self.state = state
        self.inbound = queue.Queue()
        self.sent_frames = []
        self.auth_event = threading.Event()
        self.closed = False
        self.close_reason = None
        self.close_message = None
        self.fail_next_send = False

        # Queue initial WS auth frame (including capabilities and state)
        auth_msg = {"type": "auth", "token": device_token}
        if capabilities is not None:
            auth_msg["capabilities"] = capabilities
        if state is not None:
            auth_msg["state"] = state
        self.inbound.put(json.dumps(auth_msg))

        self._thread = threading.Thread(
            target=lambda: self.dc.handle_ws_connection(self, {"QUERY_STRING": ""}),
            daemon=True,
        )
        self._thread.start()
        if not self.auth_event.wait(timeout=3.0):
            raise RuntimeError("Simulated WebSocket failed to complete auth_ok handshake")

    def receive(self, timeout=None):
        if self.closed:
            return None
        try:
            item = self.inbound.get(timeout=timeout if timeout is not None else 0.5)
            return item
        except queue.Empty:
            return None if self.closed else json.dumps({"type": "heartbeat"})

    def push_client_frame(self, payload: dict):
        if not self.closed:
            self.inbound.put(json.dumps(payload))

    def send(self, payload: str):
        if self.closed:
            raise RuntimeError("WebSocket already closed")
        if self.fail_next_send:
            self.fail_next_send = False
            raise RuntimeError("Simulated transient socket drop before ack")

        frame = json.loads(payload) if isinstance(payload, str) else payload
        self.sent_frames.append(frame)
        ftype = frame.get("type")
        if ftype in ("connected", "auth_ok"):
            self.auth_event.set()
            return

        if ftype == "command" and self.responder is not None:
            cmd_id = frame["id"]
            # Send v2 ack followed by reply result over real WS receive loop
            reply = self.responder(frame)
            if reply is not None:
                def _deliver():
                    self.push_client_frame({"v": 2, "type": "ack", "id": cmd_id})
                    reply_frame = {"v": 2, "type": "result", **reply}
                    self.push_client_frame(reply_frame)

                threading.Thread(target=_deliver, daemon=True).start()

    def close(self, reason=None, message=None):
        self.closed = True
        self.close_reason = reason
        self.close_message = message
        self.inbound.put(None)


class _DummyMemoryEngine:
    def __init__(self, db):
        self.db = db

    def build_context_sync(self, *args, **kwargs):
        return ""

    def should_skip_memory_for_turn(self, *args, **kwargs):
        return True

    def write_turn_facts(self, *args, **kwargs):
        return None


class _ScriptedLLMGateway:
    """Deterministic LLM stub that emits real tool calls on prompt turns and summarizes results."""

    def __init__(self, scenario_fn):
        self.scenario_fn = scenario_fn
        self.calls = []

    def get_tier2_reasoning(self):
        return "medium"

    async def complete(self, messages, tools=None, **kwargs):
        self.calls.append({"messages": messages, "tools": tools})
        return await self.scenario_fn(messages, tools or [], len(self.calls))


class TestE2EPhoneToPCConnectivity(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="aiva_e2e_conn_")
        self._old_env_file = os.environ.get("AIVA_ENV_FILE")
        self.env_path = os.path.join(self.tmpdir, ".env")
        with open(self.env_path, "w", encoding="utf-8") as fh:
            fh.write(
                "AIVA_ADMIN_EMAIL=alice@example.com\n"
                "AIVA_USER_CAN_SEND_WHATSAPP=true\n"
                "AIVA_REQUIRE_NEW_DEVICE_APPROVAL=true\n"
                "AIVA_ENABLE_PLANNING=0\n"
                "AIVA_ENABLE_SELF_CHECK=0\n"
            )
        os.environ["AIVA_ENV_FILE"] = self.env_path

        self.db_path = os.path.join(self.tmpdir, "e2e.db")
        self.art_dir = os.path.join(self.tmpdir, "artifacts")
        self.db = DatabaseService(db_path=self.db_path)
        self.auth = AuthService(db=self.db)
        self.dm = DeviceManager(db=self.db)
        self.dc = DeviceChannel(db=self.db, device_manager=self.dm)
        self.art = ArtifactService(db=self.db, storage_dir=self.art_dir)
        self.wa = WhatsAppService(db=self.db, kernel=None)

        aiva_server.invalidate_user_gate_cache()
        self.client = aiva_server.app.test_client()

        self.alice = self.db.create_user("u_alice", "alice@example.com", name="Alice", onboarded=1, gate_state="active")
        self.bob = self.db.create_user("u_bob", "bob@example.com", name="Bob", onboarded=1, gate_state="active")
        self.db.add_whatsapp_contact("u_alice", "Dad", "+919900000001", aliases=["dad"], trusted=True)

        self.alice_otp_tok = self.auth.generate_tokens("u_alice", "alice@example.com", otp_verified_at=int(time.time()))
        self.bob_otp_tok = self.auth.generate_tokens("u_bob", "bob@example.com", otp_verified_at=int(time.time()))

        self._loop = asyncio.new_event_loop()
        self._loop_thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._loop_thread.start()
        self.dc.set_event_loop(self._loop)

        self._patchers = [
            patch.object(aiva_server, "db", self.db),
            patch.object(aiva_server, "auth_service", self.auth),
            patch.object(aiva_server, "device_manager", self.dm),
            patch.object(aiva_server, "device_channel", self.dc),
            patch.object(aiva_server, "artifact_service", self.art),
            patch.object(aiva_server, "kernel_loop", self._loop),
        ]
        for p in self._patchers:
            p.start()

    def tearDown(self):
        for p in reversed(self._patchers):
            p.stop()
        aiva_server.invalidate_user_gate_cache()
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._loop_thread.join(timeout=2.0)
            self._loop.close()
        except Exception:
            pass
        try:
            conn = getattr(getattr(self.db, "_local", None), "conn", None)
            if conn:
                conn.close()
                self.db._local.conn = None
        except Exception:
            pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        if self._old_env_file is None:
            os.environ.pop("AIVA_ENV_FILE", None)
        else:
            os.environ["AIVA_ENV_FILE"] = self._old_env_file

    def _run(self, coro, timeout=15.0):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=timeout)

    def _pc_tools(self):
        return [
            {"name": "lock_screen", "description": "Lock the Windows screen.", "params": {}, "danger_level": "low"},
            {
                "name": "take_screenshot",
                "description": "Capture screen image.",
                "params": {"monitor": {"type": "string"}},
                "danger_level": "low",
            },
            {
                "name": "set_volume",
                "description": "Set system volume 0..100.",
                "params": {"level": {"type": "integer"}},
                "danger_level": "low",
            },
            {"name": "shutdown", "description": "Shut down Windows PC.", "params": {}, "danger_level": "high"},
            {"name": "restart", "description": "Restart Windows PC.", "params": {}, "danger_level": "high"},
        ]

    def _register_pc_and_phone(self):
        h_otp = {"Authorization": f"Bearer {self.alice_otp_tok['access_token']}"}
        pc_resp = self.client.post(
            "/api/devices/register",
            headers=h_otp,
            json={"name": "Alice Laptop", "platform": "windows", "capabilities": self._pc_tools()},
        )
        self.assertEqual(pc_resp.status_code, 201)
        pc_data = pc_resp.get_json()
        pc_id = pc_data["device"]["id"]
        self.assertTrue(pc_data["device"]["approved"])

        pc_device_token = pc_data["device_token"]

        pc_tok = self.auth.generate_tokens("u_alice", "alice@example.com", device_id=pc_id)
        h_pc = {"Authorization": f"Bearer {pc_tok['access_token']}"}

        # Phone registered from non-OTP session -> requires approval
        phone_resp = self.client.post(
            "/api/devices/register",
            headers=h_pc,
            json={"name": "Alice Phone", "platform": "android", "capabilities": []},
        )
        self.assertEqual(phone_resp.status_code, 201)
        phone_data = phone_resp.get_json()
        phone_id = phone_data["device"]["id"]
        phone_device_token = phone_data["device_token"]
        self.assertTrue(phone_data["requires_approval"])
        self.assertIsNone(phone_data.get("tokens"))

        # Pending phone token & refresh are rejected before approval
        phone_pending_tok = self.auth.generate_tokens("u_alice", "alice@example.com", device_id=phone_id)
        h_phone_pending = {"Authorization": f"Bearer {phone_pending_tok['access_token']}"}
        blocked = self.client.post(
            f"/api/devices/{pc_id}/execute",
            headers=h_phone_pending,
            json={"tool": "lock_screen", "params": {}},
        )
        self.assertIn(blocked.status_code, (401, 403))
        blocked_ref = self.client.post(
            "/api/auth/refresh",
            json={"refresh_token": phone_pending_tok["refresh_token"]},
        )
        self.assertEqual(blocked_ref.status_code, 401)

        # Existing approved PC approves Phone
        app_resp = self.client.post(f"/api/devices/{phone_id}/approve", headers=h_pc)
        self.assertEqual(app_resp.status_code, 200)
        self.assertTrue(self.dm.get_device(phone_id)["approved"])

        # Phone obtains & refreshes device-bound JWT cleanly -> now valid
        phone_approved_tok = self.auth.generate_tokens("u_alice", "alice@example.com", device_id=phone_id)
        ref_resp = self.client.post(
            "/api/auth/refresh",
            json={"refresh_token": phone_approved_tok["refresh_token"]},
        )
        self.assertEqual(ref_resp.status_code, 200)
        phone_tok = ref_resp.get_json()["tokens"]
        h_phone = {"Authorization": f"Bearer {phone_tok['access_token']}"}

        return pc_id, pc_device_token, h_pc, phone_id, phone_device_token, phone_tok, h_phone

    def _build_orchestrator(self, gateway):
        caps = CapabilityRegistry()
        dc = self.dc
        dm = self.dm

        async def _dispatch_cap(action_dict, tool_override=None, param_builder=None):
            uid = action_dict["user_id"]
            params = dict(action_dict.get("parameters") or {})
            if param_builder:
                params = param_builder(action_dict, params)
            tool_name = tool_override or action_dict.get("action")
            return await dc.dispatch_command(
                user_id=uid,
                action=tool_name,
                params=params,
                target_device_name=action_dict.get("device_name"),
                confirmed=bool(action_dict.get("confirmed", True)),
            )

        caps.register(
            "system_power",
            lambda a: _dispatch_cap(
                a,
                tool_override=("lock_screen" if a.get("parameters", {}).get("power_action", "lock") == "lock" else a.get("parameters", {}).get("power_action")),
            ),
        )
        caps.register("take_screenshot", lambda a: _dispatch_cap(a, tool_override="take_screenshot"))
        caps.register(
            "device_execute",
            lambda a: dc.dispatch_command(
                user_id=a["user_id"],
                action=a.get("tool") or a.get("parameters", {}).get("tool", ""),
                params=a.get("parameters", {}).get("params") or {},
                target_device_name=a.get("device_name"),
                to_device=a.get("to_device"),
                confirmed=bool(a.get("confirmed", True)),
            ),
        )

        class _KernelProxy:
            def __init__(self, dchan, dman, art_svc):
                self.device_channel = dchan
                self.device_manager = dman
                self.artifact_service = art_svc
                self.memory_engine = _DummyMemoryEngine(dman.db)

        reg = ToolRegistry()
        kproxy = _KernelProxy(dc, dm, self.art)
        register_builtin_tools(
            reg,
            kernel=kproxy,
            capability_registry=caps,
            whatsapp_service=self.wa,
            memory_engine=kproxy.memory_engine,
            db=self.db,
            artifact_service=self.art,
        )
        return AgentOrchestrator(
            registry=reg,
            llm_gateway=gateway,
            memory_engine=kproxy.memory_engine,
            device_channel=self.dc,
        )

    def test_full_e2e_phone_to_pc_matrix(self):
        pc_id, pc_dev_tok, h_pc, phone_id, phone_dev_tok, phone_tok, h_phone = self._register_pc_and_phone()
        pc_locked = {"value": False}
        fake_jpeg = b"\xff\xd8\xff\xe0MOCK_JPEG_BYTES_123456"
        client = self.client

        def pc_responder(frame):
            tool = frame.get("tool")
            cid = frame["id"]
            if tool == "lock_screen":
                pc_locked["value"] = True
                self.dm.update_heartbeat(pc_id, "online", state={"locked": True, "battery": {"percent": 88, "charging": True}})
                return {"id": cid, "status": "ok", "result": {"message": "Laptop locked."}}
            if tool == "take_screenshot":
                if pc_locked["value"]:
                    return {
                        "id": cid,
                        "status": "error",
                        "error_code": "PC_LOCKED",
                        "result": {"message": "Your laptop is locked; unlock it to capture the screen."},
                    }
                up_meta = client.post(
                    "/api/artifacts/upload-url",
                    headers=h_pc,
                    json={"filename": "screen.jpg", "mime_type": "image/jpeg"},
                ).get_json()
                up_res = client.put(up_meta["upload_path"], data=fake_jpeg).get_json()["artifact"]
                return {
                    "id": cid,
                    "status": "ok",
                    "result": {"message": "Screenshot captured.", "width": 1920, "height": 1080},
                    "artifacts": [up_res],
                }
            if tool == "set_volume":
                # Simulated hang for timeout verification when level == 999
                if (frame.get("params") or {}).get("level") == 999:
                    return None
                return {"id": cid, "status": "ok", "result": {"message": "Volume set."}}
            if tool in ("shutdown", "restart"):
                return {
                    "id": cid,
                    "status": "ok",
                    "result": {"message": f"PC will {tool} now. AIVA will lose contact until it restarts."},
                }
            return {"id": cid, "status": "error", "error_code": "UNKNOWN", "result": {}}

        pc_ws = _SimulatedDeviceSocket(
            self.dc,
            pc_dev_tok,
            responder=pc_responder,
            capabilities=self._pc_tools(),
            state={"locked": False, "battery": {"percent": 88, "charging": True}},
        )
        phone_ws = _SimulatedDeviceSocket(
            self.dc,
            phone_dev_tok,
            capabilities=[],
            state={},
        )

        # 1. Direct quick-action lock_screen from Phone -> PC (no LLM, no confirmation required)
        lock_res = client.post(f"/api/devices/{pc_id}/execute", headers=h_phone, json={"tool": "lock_screen", "params": {}})
        self.assertEqual(lock_res.status_code, 200)
        lock_body = lock_res.get_json()
        self.assertEqual(lock_body["status"], "ok")
        self.assertEqual(lock_body["device_id"], pc_id)
        self.assertEqual(pc_ws.sent_frames[-1]["from_device"], phone_id)
        self.assertEqual(pc_ws.sent_frames[-1]["to_device"], pc_id)
        self.assertTrue(pc_locked["value"])

        # 2. PC_LOCKED error when taking screenshot while laptop is locked
        locked_sc = client.post(f"/api/devices/{pc_id}/execute", headers=h_phone, json={"tool": "take_screenshot", "params": {}})
        self.assertEqual(locked_sc.status_code, 200)
        self.assertEqual(locked_sc.get_json()["status"], "error")
        self.assertEqual(locked_sc.get_json()["error_code"], "PC_LOCKED")

        # Unlock PC and test AgentOrchestrator: natural-language screenshot + chained WhatsApp send
        pc_locked["value"] = False
        self.dm.update_heartbeat(pc_id, "online", state={"locked": False, "battery": {"percent": 88, "charging": True}})

        sent_wa_payloads = []

        class _MockBridgeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"status": "sent", "id": "wamid_123"}).encode("utf-8")

        async def _chained_llm(messages, tools, call_idx):
            # Confirm live device context is injected for the LLM brain
            sys_prompt = messages[0]["content"]
            self.assertIn("Alice Laptop", sys_prompt)
            self.assertIn("take_screenshot", sys_prompt)
            if call_idx == 1:
                return LLMResponse(
                    tool_calls=[LLMToolCall(id="tc1", name="screenshot", arguments={"mode": "capture"})]
                )
            if call_idx == 2:
                # Extract artifact_id from fenced tool output
                last_msg = messages[-1]["content"]
                self.assertIn("/api/artifacts/", last_msg)
                import re
                m = re.search(r"/api/artifacts/([0-9a-f-]+)", last_msg)
                self.assertIsNotNone(m)
                aid = m.group(1)
                return LLMResponse(
                    tool_calls=[
                        LLMToolCall(
                            id="tc2",
                            name="whatsapp_send",
                            arguments={"contact": "Dad", "message": "Laptop screenshot", "artifact_id": aid},
                        )
                    ]
                )
            return LLMResponse(text="Took the laptop screenshot and sent it to Dad on WhatsApp.")

        orch = self._build_orchestrator(_ScriptedLLMGateway(_chained_llm))

        def _fake_urlopen(req, timeout=None):
            sent_wa_payloads.append((req.full_url, json.loads(req.data.decode("utf-8"))))
            return _MockBridgeResp()

        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            turn_res = self._run(
                orch.handle_turn("Aiva, take a screenshot of my laptop and send it to Dad on WhatsApp", user_id="u_alice", channel="hud")
            )

        self.assertIn("Dad", turn_res["response"])
        self.assertEqual(len(turn_res.get("artifacts") or []), 1)
        art_obj = turn_res["artifacts"][0]
        self.assertTrue(art_obj["url"].startswith("/api/artifacts/"))
        self.assertEqual(len(sent_wa_payloads), 1)
        self.assertEqual(sent_wa_payloads[0][1]["image_base64"], base64.b64encode(fake_jpeg).decode("ascii"))
        self.assertEqual(sent_wa_payloads[0][1]["mime_type"], "image/jpeg")

        # Verify owner can download artifact over HTTP
        dl_alice = client.get(art_obj["url"], headers=h_phone)
        self.assertEqual(dl_alice.status_code, 200)
        self.assertEqual(dl_alice.data, fake_jpeg)

        # 3. Dangerous-tool confirmation enforcement on shutdown
        deny_shutdown = client.post(
            f"/api/devices/{pc_id}/execute",
            headers=h_phone,
            json={"tool": "shutdown", "params": {}, "confirmed": False},
        )
        self.assertEqual(deny_shutdown.status_code, 200)
        self.assertEqual(deny_shutdown.get_json()["status"], "denied")
        self.assertTrue(deny_shutdown.get_json().get("requires_confirmation"))
        self.assertEqual(deny_shutdown.get_json()["error_code"], "CONFIRMATION_REQUIRED")

        ok_shutdown = client.post(
            f"/api/devices/{pc_id}/execute",
            headers=h_phone,
            json={"tool": "shutdown", "params": {}, "confirmed": True},
        )
        self.assertEqual(ok_shutdown.status_code, 200)
        self.assertEqual(ok_shutdown.get_json()["status"], "ok")
        self.assertIn("lose contact", ok_shutdown.get_json()["result"]["message"])

        # 4. Cross-user isolation: Bob cannot read, execute, route, approve, or download Alice's resources
        h_bob = {"Authorization": f"Bearer {self.bob_otp_tok['access_token']}"}
        self.assertEqual(client.get(f"/api/devices/{pc_id}/tools", headers=h_bob).status_code, 404)
        self.assertIn(
            client.post(f"/api/devices/{pc_id}/execute", headers=h_bob, json={"tool": "lock_screen"}).status_code,
            (403, 404),
        )
        self.assertEqual(
            client.post(
                "/api/devices/route",
                headers=h_bob,
                json={"to_device": pc_id, "tool": "lock_screen", "params": {}},
            ).status_code,
            403,
        )
        self.assertEqual(client.get(art_obj["url"], headers=h_bob).status_code, 404)

        # 5. Future-proofing: PC -> Phone returns clean TOOL_NOT_AVAILABLE
        pc_to_phone = client.post(
            "/api/devices/route",
            headers=h_pc,
            json={"to_device": phone_id, "tool": "lock_screen", "params": {}},
        )
        self.assertEqual(pc_to_phone.status_code, 200)
        self.assertEqual(pc_to_phone.get_json()["status"], "error")
        self.assertEqual(pc_to_phone.get_json()["error_code"], "TOOL_NOT_AVAILABLE")

        # 6. Pre-ack socket drop retries once on reconnected WS + idempotent cmd_id
        pc_ws.fail_next_send = True

        def _swap_socket():
            time.sleep(0.05)
            pc_ws.close(reason="simulated_drop")
            _SimulatedDeviceSocket(
                self.dc,
                pc_dev_tok,
                responder=pc_responder,
                capabilities=self._pc_tools(),
                state={"locked": False},
            )

        threading.Thread(target=_swap_socket, daemon=True).start()
        idem_id = "cmd_e2e_retry_1"
        retry_reply = self._run(
            self.dc.route_envelope(
                user_id="u_alice",
                tool="set_volume",
                params={"level": 40},
                from_device=phone_id,
                to_device=pc_id,
                cmd_id=idem_id,
                timeout=3.0,
            )
        )
        self.assertEqual(retry_reply["status"], "ok")
        pc_ws_2_obj = self.dc._connections[pc_id]
        cmd_frames_before_cache = [f for f in pc_ws_2_obj.sent_frames if f.get("type") == "command"]
        self.assertEqual(len(cmd_frames_before_cache), 1)

        # Sending same cmd_id replays cached idempotent reply without hitting WS again
        cached_reply = self._run(
            self.dc.route_envelope(
                user_id="u_alice",
                tool="set_volume",
                params={"level": 40},
                from_device=phone_id,
                to_device=pc_id,
                cmd_id=idem_id,
                timeout=3.0,
            )
        )
        self.assertEqual(cached_reply["status"], "ok")
        cmd_frames_after_cache = [f for f in pc_ws_2_obj.sent_frames if f.get("type") == "command"]
        self.assertEqual(len(cmd_frames_after_cache), 1)

        # 7. Command timeout
        timeout_reply = self._run(
            self.dc.route_envelope(
                user_id="u_alice",
                tool="set_volume",
                params={"level": 999},
                from_device=phone_id,
                to_device=pc_id,
                timeout=0.2,
            )
        )
        self.assertEqual(timeout_reply["status"], "timeout")
        self.assertEqual(timeout_reply["error_code"], "TIMEOUT")

        # 8. Offline target returns immediately with last_seen & does NOT queue in v1
        self.dc.disconnect_device(pc_id, reason="pc_offline")
        offline_res = client.post(f"/api/devices/{pc_id}/execute", headers=h_phone, json={"tool": "lock_screen", "params": {}})
        self.assertEqual(offline_res.status_code, 200)
        off_json = offline_res.get_json()
        self.assertEqual(off_json["status"], "offline")
        self.assertEqual(off_json["error_code"], "DEVICE_OFFLINE")
        self.assertIn("last_seen", off_json)
        self.assertEqual(len(self.dc.list_queued_actions("u_alice")), 0)

        # 9. Revoking phone immediately disconnects its WS and invalidates JWT + refresh token
        rev_res = client.delete(f"/api/devices/{phone_id}", headers=h_pc)
        self.assertEqual(rev_res.status_code, 200)
        self.assertTrue(phone_ws.closed)
        self.assertEqual(client.get("/api/devices", headers=h_phone).status_code, 401)
        rev_refresh = client.post(
            "/api/auth/refresh",
            json={"refresh_token": phone_tok["refresh_token"], "device_id": phone_id},
        )
        self.assertEqual(rev_refresh.status_code, 401)

        # 10. Audit log contains entries with who/from/to/tool/result/time
        audit_resp = client.get("/api/devices/audit-logs", headers=h_pc)
        self.assertEqual(audit_resp.status_code, 200)
        logs = audit_resp.get_json()["audit_logs"]
        tools_logged = {row["tool"] for row in logs}
        self.assertTrue({"lock_screen", "take_screenshot", "shutdown", "set_volume"}.issubset(tools_logged))
        sample_log = next(row for row in logs if row["tool"] == "lock_screen")
        self.assertEqual(sample_log["user_id"], "u_alice")
        self.assertEqual(sample_log["to_device"], pc_id)
        self.assertIsNotNone(sample_log.get("created_at") or sample_log.get("timestamp"))
        pc_ws_2_obj.close()

    def test_nl_lock_and_discovery_api(self):
        pc_id, pc_dev_tok, h_pc, phone_id, phone_dev_tok, phone_tok, h_phone = self._register_pc_and_phone()
        pc_locked = {"called": False}

        def pc_responder(frame):
            if frame.get("tool") == "lock_screen":
                pc_locked["called"] = True
                return {"id": frame["id"], "status": "ok", "result": {"message": "Laptop locked."}}
            return {"id": frame["id"], "status": "error", "error_code": "UNKNOWN", "result": {}}

        pc_ws = _SimulatedDeviceSocket(
            self.dc,
            pc_dev_tok,
            responder=pc_responder,
            capabilities=self._pc_tools(),
            state={"locked": False},
        )
        try:
            async def _lock_llm(messages, tools, call_idx):
                if call_idx == 1:
                    return LLMResponse(
                        tool_calls=[LLMToolCall(id="tc_lock", name="power_control", arguments={"action": "lock"})]
                    )
                return LLMResponse(text="Your laptop is now locked.")

            orch = self._build_orchestrator(_ScriptedLLMGateway(_lock_llm))
            res = self._run(orch.handle_turn("Aiva, lock my laptop", user_id="u_alice", channel="hud"))
            self.assertTrue(pc_locked["called"])
            self.assertIn("locked", res["response"].lower())

            disc = self.client.get("/api/discovery/status", headers=h_phone)
            self.assertIn(disc.status_code, (200, 503))
        finally:
            pc_ws.close()


if __name__ == "__main__":
    unittest.main()
