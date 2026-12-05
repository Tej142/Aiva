import asyncio
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

import aiva_server
from services.artifact_service import ArtifactService
from services.auth_service import AuthService
from services.database_service import DatabaseService
from services.device_channel import DeviceChannel
from services.device_manager import DeviceManager


class _FakeWs:
    def __init__(self):
        self.sent = []
        self.closed = False
        self.close_reason = None

    def send(self, payload):
        if self.closed:
            raise RuntimeError("Socket closed")
        self.sent.append(json.loads(payload) if isinstance(payload, str) else payload)

    def close(self, reason=None, message=None):
        self.closed = True
        self.close_reason = reason


class TestPhase1DeviceProtocol(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="aiva_p1_proto_")
        self.db_path = os.path.join(self.tmpdir, "p1.db")
        self.art_dir = os.path.join(self.tmpdir, "artifacts")
        self.db = DatabaseService(db_path=self.db_path)
        self.auth = AuthService(db=self.db)
        self.dm = DeviceManager(db=self.db)
        self.dc = DeviceChannel(db=self.db, device_manager=self.dm)
        self.art = ArtifactService(db=self.db, storage_dir=self.art_dir)
        aiva_server.invalidate_user_gate_cache()
        self.client = aiva_server.app.test_client()

        self.user_a = self.db.create_user("u_alice", "alice@example.com", name="Alice", onboarded=1, gate_state="active")
        self.user_b = self.db.create_user("u_bob", "bob@example.com", name="Bob", onboarded=1, gate_state="active")
        self.tok_a = self.auth.generate_tokens("u_alice", "alice@example.com", otp_verified_at=int(time.time()))
        self.tok_b = self.auth.generate_tokens("u_bob", "bob@example.com", otp_verified_at=int(time.time()))

    def tearDown(self):
        aiva_server.invalidate_user_gate_cache()
        try:
            conn = getattr(getattr(self.db, "_local", None), "conn", None)
            if conn:
                conn.close()
                self.db._local.conn = None
        except Exception:
            pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_pc_to_phone_tool_not_available_and_envelope_routing(self):
        _, _, pc_reg = self.dm.register_device(
            "u_alice",
            "Alice Laptop",
            platform="windows",
            capabilities=[{"name": "lock_screen", "description": "Lock", "params": {}, "danger_level": "low"}],
        )
        _, _, phone_reg = self.dm.register_device(
            "u_alice",
            "Alice Pixel",
            platform="android",
            capabilities=[],
        )
        pc_id = pc_reg["device"]["id"]
        phone_id = phone_reg["device"]["id"]

        pc_ws = _FakeWs()
        phone_ws = _FakeWs()
        self.dc._register_ws_session(
            pc_id,
            "u_alice",
            pc_ws,
            capabilities=pc_reg["device"]["capabilities"],
            capabilities_explicit=True,
            state={"locked": False, "battery": {"percent": 82, "charging": True}},
        )
        self.dc._register_ws_session(
            phone_id,
            "u_alice",
            phone_ws,
            capabilities=[],
            capabilities_explicit=True,
            state={},
        )

        # Route from simulated PC to simulated Phone -> clean TOOL_NOT_AVAILABLE
        res = asyncio.run(
            self.dc.route_envelope(
                user_id="u_alice",
                tool="lock_screen",
                params={},
                from_device=pc_id,
                to_device=phone_id,
            )
        )
        self.assertEqual(res["status"], "error")
        self.assertEqual(res["error_code"], "TOOL_NOT_AVAILABLE")

    def test_signed_artifact_upload_download_isolation_and_expiry(self):
        with patch.object(aiva_server, "db", self.db), \
             patch.object(aiva_server, "auth_service", self.auth), \
             patch.object(aiva_server, "device_manager", self.dm), \
             patch.object(aiva_server, "device_channel", self.dc), \
             patch.object(aiva_server, "artifact_service", self.art):

            h_a = {"Authorization": f"Bearer {self.tok_a['access_token']}"}
            h_b = {"Authorization": f"Bearer {self.tok_b['access_token']}"}

            t_resp = self.client.post(
                "/api/artifacts/upload-url",
                headers=h_a,
                json={"filename": "screen.jpg", "mime_type": "image/jpeg"},
            )
            self.assertEqual(t_resp.status_code, 200)
            ticket = t_resp.get_json()
            aid = ticket["artifact_id"]

            up_resp = self.client.put(ticket["upload_path"], data=b"\xff\xd8\xff\xe0fakejpegdata")
            self.assertEqual(up_resp.status_code, 201)
            art_meta = up_resp.get_json()["artifact"]
            self.assertEqual(art_meta["id"], aid)

            # Owner can download
            dl_a = self.client.get(art_meta["url"], headers=h_a)
            self.assertEqual(dl_a.status_code, 200)
            self.assertEqual(dl_a.data, b"\xff\xd8\xff\xe0fakejpegdata")

            # Cross-user download is rejected
            dl_b = self.client.get(art_meta["url"], headers=h_b)
            self.assertEqual(dl_b.status_code, 404)

            # Expired artifact is auto-purged
            self.db.get_connection().execute(
                "UPDATE artifacts SET expires_at = ? WHERE id = ?",
                (time.time() - 5, aid),
            )
            self.db.get_connection().commit()
            purged = self.art.purge_expired_artifacts()
            self.assertEqual(purged, 1)
            dl_after = self.client.get(art_meta["url"], headers=h_a)
            self.assertEqual(dl_after.status_code, 404)

    def test_heartbeat_staleness_and_new_device_approval(self):
        with patch.object(aiva_server, "db", self.db), \
             patch.object(aiva_server, "auth_service", self.auth), \
             patch.object(aiva_server, "device_manager", self.dm), \
             patch.object(aiva_server, "device_channel", self.dc):

            # 1st device auto-approved
            h_a = {"Authorization": f"Bearer {self.tok_a['access_token']}"}
            r1 = self.client.post("/api/devices/register", headers=h_a, json={"name": "Laptop", "platform": "windows"})
            self.assertEqual(r1.status_code, 201)
            dev1 = r1.get_json()["device"]
            self.assertTrue(dev1["approved"])

            # 2nd device with non-OTP token requires approval
            non_otp_tok = self.auth.generate_tokens("u_alice", "alice@example.com", device_id=dev1["id"])
            h_non_otp = {"Authorization": f"Bearer {non_otp_tok['access_token']}"}
            r2 = self.client.post(
                "/api/devices/register",
                headers=h_non_otp,
                json={"name": "New Phone", "platform": "android"},
            )
            self.assertEqual(r2.status_code, 201)
            d2_json = r2.get_json()
            self.assertTrue(d2_json["requires_approval"])
            dev2_id = d2_json["device"]["id"]

            # Approve from existing device 1
            app_resp = self.client.post(f"/api/devices/{dev2_id}/approve", headers=h_non_otp)
            self.assertEqual(app_resp.status_code, 200)
            self.assertTrue(self.dm.get_device(dev2_id)["approved"])

            # Heartbeat staleness marks offline after 30s
            ws1 = _FakeWs()
            self.dc._register_ws_session(dev1["id"], "u_alice", ws1, state={"locked": True})
            self.dc._device_last_hb[dev1["id"]] = time.time() - 45.0
            reaped = self.dc.reap_stale_connections()
            self.assertIn(dev1["id"], reaped)
            self.assertFalse(self.dc.is_device_online(dev1["id"]))
            self.assertEqual(self.dm.get_device(dev1["id"])["status"], "offline")


if __name__ == "__main__":
    unittest.main()
