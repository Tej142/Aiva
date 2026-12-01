"""Phase 4 tests: Permission tiers 0-3, WhatsApp no-signature & sender-only alerts, offline device queueing."""

import asyncio
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import MagicMock

from core.agent.policy import RISK_CONFIRM, RISK_LOW, RISK_READ, evaluate_tool_risk
from core.agent.tools.builtin import register_builtin_tools
from core.agent.tools.registry import ToolContext, ToolRegistry, ToolSpec
from services.database_service import DatabaseService
from services.device_channel import DeviceChannel
from services.device_manager import DeviceManager
from services.whatsapp_service import WhatsAppService


class TestJarvisPhase4TiersWhatsappDevice(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="aiva_p4_")
        self._old_env_file = os.environ.get("AIVA_ENV_FILE")
        self.env_path = os.path.join(self.tmpdir, ".env")
        with open(self.env_path, "w", encoding="utf-8") as fh:
            fh.write("AIVA_ADMIN_EMAIL=charanpc1420091@gmail.com\nAIVA_USER_CAN_SEND_WHATSAPP=false\n")
        os.environ["AIVA_ENV_FILE"] = self.env_path

        self.db = DatabaseService(os.path.join(self.tmpdir, "p4.db"))
        self.uid = "user_p4"
        self.db.create_user(self.uid, "charanpc1420091@gmail.com", "Charan", gate_state="active")
        self.db.add_whatsapp_contact(self.uid, "Dad", "+919900000001", aliases=["dad", "papa"], trusted=True)
        self.db.add_whatsapp_contact(self.uid, "Alex K", "+919900000002", aliases=["alex"], trusted=True)
        self.db.add_whatsapp_contact(self.uid, "Alex M", "+919900000003", aliases=["alex"], trusted=True)

    def tearDown(self):
        if self._old_env_file is None:
            os.environ.pop("AIVA_ENV_FILE", None)
        else:
            os.environ["AIVA_ENV_FILE"] = self._old_env_file
        try:
            conn = getattr(getattr(self.db, "_local", None), "conn", None)
            if conn is not None:
                conn.close()
                self.db._local.conn = None
        except Exception:
            pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_permission_tiers_0_through_3(self):
        reg = ToolRegistry()
        wa = WhatsAppService(db=self.db, kernel=None)
        register_builtin_tools(reg, whatsapp_service=wa, db=self.db)

        # Tier 0 & Tier 1 run automatically
        t0 = reg.get("calculate")
        self.assertEqual(t0.risk_tier, 0)
        self.assertTrue(evaluate_tool_risk(t0, {"expression": "2+2"}, ToolContext(user_id=self.uid)).allowed)

        t1 = reg.get("open_apps_urls")
        self.assertEqual(t1.risk_tier, 1)
        self.assertTrue(evaluate_tool_risk(t1, {"app_name": "chrome"}, ToolContext(user_id=self.uid)).allowed)

        # Tier 2 whatsapp_send: runs immediately when unambiguous explicit contact, blocks/disambiguates when 2 match
        t2_wa = reg.get("whatsapp_send")
        self.assertEqual(t2_wa.risk_tier, 2)
        d_unambig = evaluate_tool_risk(
            t2_wa,
            {"contact": "Dad", "message": "bring snacks"},
            ToolContext(user_id=self.uid),
            preflight=t2_wa.preflight({"contact": "Dad", "message": "bring snacks"}, ToolContext(user_id=self.uid)),
        )
        self.assertTrue(d_unambig.allowed)

        d_ambig = evaluate_tool_risk(
            t2_wa,
            {"contact": "Alex", "message": "hi"},
            ToolContext(user_id=self.uid),
            preflight=t2_wa.preflight({"contact": "Alex", "message": "hi"}, ToolContext(user_id=self.uid)),
        )
        self.assertFalse(d_ambig.allowed)
        self.assertEqual(d_ambig.reason, "contact_ambiguous")

        # Tier 3 destructive tool: always confirms
        wipe_spec = ToolSpec(
            name="wipe_vault",
            description="Erase vault keys",
            parameters={"type": "object", "properties": {}},
            handler=lambda a, c: None,
            risk_tier=3,
        )
        d_t3 = evaluate_tool_risk(wipe_spec, {}, ToolContext(user_id=self.uid, confirmed=False))
        self.assertFalse(d_t3.allowed)
        self.assertTrue(d_t3.requires_confirmation)
        self.assertTrue(evaluate_tool_risk(wipe_spec, {}, ToolContext(user_id=self.uid, confirmed=True)).allowed)

    def test_whatsapp_no_signature_and_announce_sender_only(self):
        wa = WhatsAppService(db=self.db, kernel=None)
        sent = []

        async def _fake_send(phone_e164, text, user_id=None, **kwargs):
            sent.append((phone_e164, text, kwargs))
            return {"status": "success"}

        wa.send_whatsapp_message = _fake_send
        res = asyncio.run(wa.send_to_contact(self.uid, "Dad", "Come home early"))
        self.assertEqual(res["status"], "success")
        self.assertEqual(sent[0][1], "Come home early")
        self.assertTrue(sent[0][2].get("raw_verbatim"))

        # Incoming message announces ONLY sender until user commands read
        alerts = []

        async def _notify_send(phone, text, uid, jid=None):
            alerts.append(text)
            return {"status": "success"}

        wa.notifier.send_raw_fn = _notify_send
        self.db.upsert_verified_whatsapp_link(self.uid, "+919900009999")
        now_t = time.time()
        wa.notifier.capture_third_party_message(
            {"message_id": "m_in_1", "sender": "919900000001", "text": "Buy milk and eggs", "media_type": "text"},
            now_ts=now_t,
        )
        from datetime import datetime
        day_dt = datetime(2026, 12, 1, 14, 0, 0)
        stats = asyncio.run(wa.notifier.flush_due_notifications(now_ts=now_t + 150, now_dt=day_dt, cfg=None))
        self.assertEqual(stats["alerts_sent"], 1)
        self.assertEqual(alerts[0], "Message from Dad.")
        self.assertNotIn("Buy milk", alerts[0])

    def test_device_offline_offer_queue_and_auto_replay_on_reconnect(self):
        dm = DeviceManager(self.db)
        dev = dm.register_device(self.uid, "Charan Laptop")
        dc = DeviceChannel(db=self.db, device_manager=dm)

        # Dispatch while offline offers to queue
        off_res = asyncio.run(dc.dispatch_command(self.uid, "system_power", {"power_action": "lock"}))
        self.assertEqual(off_res["status"], "offline")
        self.assertEqual(off_res["error"], "device_offline")
        self.assertTrue(off_res["can_queue"])
        self.assertIn("queue", off_res["message"].lower())

        # Queue action via queue_device_action tool
        reg = ToolRegistry()
        fake_kernel = MagicMock()
        fake_kernel.device_channel = dc
        register_builtin_tools(reg, kernel=fake_kernel, db=self.db)
        q_res = asyncio.run(
            reg.execute(
                "queue_device_action",
                {"action": "system_power", "params": {"power_action": "lock"}},
                ToolContext(user_id=self.uid),
            )
        )
        self.assertEqual(q_res["status"], "success")
        self.assertEqual(len(dc.list_queued_actions(self.uid)), 1)

        # Simulate device reconnect -> queued actions auto-flushed over WebSocket
        _ok, _msg, reg_data = dev
        dev_record = reg_data["device"]
        sent_frames = []
        fake_ws = MagicMock()
        fake_ws.send = lambda payload: sent_frames.append(json.loads(payload))
        flushed = dc.flush_queued_actions(dev_record["id"], self.uid, ws=fake_ws, device_name="Charan Laptop")
        self.assertEqual(flushed, 1)
        self.assertEqual(sent_frames[0]["type"], "command")
        self.assertEqual(sent_frames[0]["action"], "system_power")
        self.assertEqual(dc.list_queued_actions(self.uid), [])


if __name__ == "__main__":
    unittest.main()
