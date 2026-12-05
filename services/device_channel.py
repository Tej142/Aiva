import asyncio
from collections import deque
import json
import os
import secrets
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs

from core.shared.logger import get_logger
from services.database_service import DatabaseService
from services.device_manager import DeviceManager, normalize_capabilities

logger = get_logger("DeviceChannel")

_DANGEROUS_TOOLS = frozenset({
    "shutdown",
    "restart",
    "reboot",
    "sleep",
    "hibernate",
    "delete",
    "delete_file",
    "run_command",
    "close_app",
})


def _get_tool_timeout(tool_name: str, explicit_timeout: Optional[float] = None) -> float:
    if explicit_timeout is not None:
        return max(1.0, float(explicit_timeout))
    t = (tool_name or "").strip().lower()
    if t in ("lock", "lock_screen"):
        return float(os.getenv("AIVA_CMD_TIMEOUT_LOCK_S", "10"))
    if t in ("screenshot", "take_screenshot", "inspect_screen"):
        return float(os.getenv("AIVA_CMD_TIMEOUT_SCREENSHOT_S", "20"))
    return float(os.getenv("AIVA_CMD_TIMEOUT_DEFAULT_S", "20"))


def _normalize_reply_status(raw_status: Optional[str]) -> str:
    s = (raw_status or "").strip().lower()
    if s in ("ok", "success"):
        return "ok"
    if s in ("denied", "permission_denied", "blocked"):
        return "denied"
    if s == "timeout":
        return "timeout"
    if s == "offline":
        return "offline"
    return "error"


class DeviceChannel:
    """
    Manages bidirectional WebSocket connections from AIVA Devices (PC, Android, future targets).
    Provides device-agnostic envelope routing, dynamic capability registry, 15s/30s heartbeat
    liveness, idempotent retry, rate limiting, nonce replay protection, and audit logging.
    """

    _instance = None
    _lock = threading.Lock()

    def __new__(cls, db: Optional[DatabaseService] = None, device_manager: Optional[DeviceManager] = None):
        with cls._lock:
            if db is not None:
                inst = super(DeviceChannel, cls).__new__(cls)
                inst._init_channel(db, device_manager)
                return inst
            if cls._instance is None:
                cls._instance = super(DeviceChannel, cls).__new__(cls)
                cls._instance._init_channel(None, None)
            return cls._instance

    def _init_channel(self, db: Optional[DatabaseService] = None, device_manager: Optional[DeviceManager] = None):
        self.db = db or DatabaseService()
        self.device_manager = device_manager or DeviceManager(self.db)

        self._connections: Dict[str, Any] = {}
        self._device_user_map: Dict[str, str] = {}
        self._device_last_hb: Dict[str, float] = {}
        self._device_capabilities: Dict[str, List[Dict[str, Any]]] = {}
        self._capabilities_advertised: Dict[str, bool] = {}
        self._pending_commands: Dict[str, asyncio.Future] = {}
        self._acked_commands: set = set()
        self._idempotent_results: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._seen_nonces: Dict[str, float] = {}
        self._rate_buckets: Dict[str, deque] = {}
        self._channel_lock = threading.Lock()
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self._reaper_started = False
        self._ensure_queue_schema()

    @property
    def heartbeat_interval_s(self) -> float:
        try:
            return max(3.0, float(os.getenv("AIVA_DEVICE_HEARTBEAT_S", "15")))
        except (TypeError, ValueError):
            return 15.0

    @property
    def offline_timeout_s(self) -> float:
        try:
            return max(6.0, float(os.getenv("AIVA_DEVICE_OFFLINE_S", "30")))
        except (TypeError, ValueError):
            return 30.0

    @property
    def rate_limit_per_min(self) -> int:
        try:
            return max(5, int(os.getenv("AIVA_DEVICE_RATE_LIMIT_PER_MIN", "60")))
        except (TypeError, ValueError):
            return 60

    def _ensure_queue_schema(self) -> None:
        try:
            conn = self.db.get_connection()
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS queued_device_actions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    params_json TEXT NOT NULL DEFAULT '{}',
                    target_device_name TEXT,
                    status TEXT NOT NULL DEFAULT 'queued',
                    created_at REAL NOT NULL,
                    dispatched_at REAL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_queued_dev_user ON queued_device_actions(user_id, status, created_at)"
            )
            conn.commit()
        except Exception as err:
            logger.warning(f"Failed initializing queued_device_actions table: {err}")

    def start_liveness_reaper(self) -> None:
        with self._channel_lock:
            if self._reaper_started:
                return
            self._reaper_started = True

        def _reaper_loop():
            while True:
                time.sleep(10.0)
                try:
                    self.reap_stale_connections()
                except Exception as err:
                    logger.debug(f"Reaper error: {err}")

        t = threading.Thread(target=_reaper_loop, daemon=True, name="aiva-device-reaper")
        t.start()

    def reap_stale_connections(self) -> List[str]:
        now = time.time()
        cutoff = now - self.offline_timeout_s
        stale_sockets = []
        with self._channel_lock:
            for dev_id, last_ts in list(self._device_last_hb.items()):
                if last_ts < cutoff:
                    ws = self._connections.pop(dev_id, None)
                    self._device_user_map.pop(dev_id, None)
                    self._device_last_hb.pop(dev_id, None)
                    if ws is not None:
                        stale_sockets.append((dev_id, ws))
        for dev_id, ws in stale_sockets:
            try:
                ws.close(reason="Heartbeat timeout")
            except Exception:
                pass
            try:
                self.db.update_device_status(dev_id, status="offline")
            except Exception:
                pass
            logger.info(f"[Liveness] Marked stale device {dev_id} offline after {self.offline_timeout_s}s")
        self.device_manager.mark_stale_devices_offline()
        return [d for d, _ in stale_sockets]

    # Legacy queue helpers preserved for test compatibility (not auto-used in v1 routing)
    def queue_action(
        self,
        user_id: str,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        target_device_name: Optional[str] = None,
    ) -> str:
        qid = str(uuid.uuid4())
        conn = self.db.get_connection()
        conn.execute(
            """
            INSERT INTO queued_device_actions (id, user_id, action, params_json, target_device_name, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'queued', ?)
            """,
            (qid, user_id, action, json.dumps(params or {}), target_device_name, time.time()),
        )
        conn.commit()
        return qid

    def list_queued_actions(self, user_id: str) -> List[Dict[str, Any]]:
        conn = self.db.get_connection()
        rows = conn.execute(
            "SELECT * FROM queued_device_actions WHERE user_id = ? AND status = 'queued' ORDER BY created_at ASC",
            (user_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["params"] = json.loads(d.get("params_json") or "{}")
            except Exception:
                d["params"] = {}
            out.append(d)
        return out

    def flush_queued_actions(self, device_id: str, user_id: str, ws: Any = None, device_name: str = "") -> int:
        return 0

    def set_event_loop(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop

    def is_device_online(self, device_id: str = "", user_id: Optional[str] = None, device_name: Optional[str] = None) -> bool:
        if device_id:
            with self._channel_lock:
                if device_id not in self._connections:
                    return False
                last_hb = self._device_last_hb.get(device_id)
                if last_hb is not None and (time.time() - last_hb) > self.offline_timeout_s:
                    return False
                return True
        if user_id:
            return self.find_target_device(user_id, target_name=device_name) is not None
        return False

    def has_connected_device(self, user_id: Optional[str]) -> bool:
        if not user_id:
            return False
        return len(self.get_online_devices_for_user(user_id)) > 0

    def get_online_devices_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        user_devices = self.device_manager.list_devices(user_id)
        now = time.time()
        with self._channel_lock:
            online_ids = {
                did
                for did in self._connections.keys()
                if (now - self._device_last_hb.get(did, now)) <= self.offline_timeout_s
            }
        result = []
        for d in user_devices:
            if d["id"] in online_ids and d.get("approved", True):
                d["is_online"] = True
                if d["id"] in self._device_capabilities:
                    d["capabilities"] = self._device_capabilities[d["id"]]
                result.append(d)
        return result

    def get_device_tools(self, device_id: str) -> List[Dict[str, Any]]:
        with self._channel_lock:
            if device_id in self._device_capabilities:
                return list(self._device_capabilities[device_id])
        dev = self.db.get_device_by_id(device_id)
        if dev:
            return list(dev.get("capabilities") or [])
        return []

    def is_tool_advertised(self, device_id: str, tool_name: str) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Returns (allowed, tool_schema_or_none). If device hasn't advertised capabilities, returns (True, None) for legacy compatibility."""
        with self._channel_lock:
            advertised = self._capabilities_advertised.get(device_id, False)
            caps = list(self._device_capabilities.get(device_id, []))
        if not advertised:
            dev = self.db.get_device_by_id(device_id)
            if dev and dev.get("capabilities"):
                caps = list(dev["capabilities"])
                advertised = True
        if not advertised:
            return True, None
        clean = (tool_name or "").strip().lower()
        for cap in caps:
            if str(cap.get("name", "")).strip().lower() == clean:
                return True, cap
        return False, None

    def find_target_device(
        self,
        user_id: str,
        target_name: Optional[str] = None,
        target_device_id: Optional[str] = None,
        required_tool: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        online_devices = self.get_online_devices_for_user(user_id)
        if not online_devices:
            return None

        if target_device_id:
            for dev in online_devices:
                if dev["id"] == target_device_id:
                    return dev
            return None

        if target_name:
            clean_target = target_name.strip().lower()
            for dev in online_devices:
                if clean_target in dev["name"].lower() or clean_target == dev["platform"].lower():
                    return dev

        if required_tool:
            matching = [d for d in online_devices if self.is_tool_advertised(d["id"], required_tool)[0]]
            if matching:
                matching.sort(key=lambda d: d.get("last_seen") or 0, reverse=True)
                return matching[0]

        # Prefer devices with control tools over empty-capability controller devices
        capable = [d for d in online_devices if (d.get("capabilities") or [])]
        pool = capable if capable else online_devices
        pool.sort(key=lambda d: d.get("last_seen") or 0, reverse=True)
        return pool[0]

    def _check_rate_limit(self, user_id: str) -> bool:
        now = time.time()
        limit = self.rate_limit_per_min
        with self._channel_lock:
            bucket = self._rate_buckets.setdefault(user_id, deque())
            cutoff = now - 60.0
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    def _check_and_record_nonce(self, nonce: str) -> bool:
        if not nonce:
            return True
        now = time.time()
        with self._channel_lock:
            expired = [k for k, ts in self._seen_nonces.items() if now - ts > 300.0]
            for k in expired:
                self._seen_nonces.pop(k, None)
            if nonce in self._seen_nonces:
                return False
            self._seen_nonces[nonce] = now
            return True

    def _register_ws_session(
        self,
        device_id: str,
        user_id: str,
        ws: Any,
        capabilities: Optional[List[Dict[str, Any]]] = None,
        capabilities_explicit: bool = False,
        state: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._channel_lock:
            old_ws = self._connections.get(device_id)
            if old_ws and old_ws != ws:
                try:
                    old_ws.close()
                except Exception:
                    pass
            self._connections[device_id] = ws
            self._device_user_map[device_id] = user_id
            self._device_last_hb[device_id] = time.time()
            if capabilities_explicit:
                norm_caps = normalize_capabilities(capabilities)
                self._device_capabilities[device_id] = norm_caps
                self._capabilities_advertised[device_id] = True
            else:
                norm_caps = None
        if norm_caps is not None:
            self.device_manager.update_capabilities(device_id, norm_caps)
        self.device_manager.update_heartbeat(device_id, status="online", state=state)

    # -------------------------------------------------------------
    # WEBSOCKET CONNECTION LIFECYCLE
    # -------------------------------------------------------------
    def handle_ws_connection(self, ws, environ: Dict[str, Any]):
        self.start_liveness_reaper()
        token = None
        query_string = environ.get("QUERY_STRING", "")
        if query_string:
            params = parse_qs(query_string)
            if "token" in params and params["token"]:
                token = params["token"][0]

        device_record = self.device_manager.verify_device_token(token) if token else None
        init_caps = None
        init_caps_explicit = False
        init_state = None

        if not device_record:
            try:
                raw_init = ws.receive(timeout=10.0)
                if raw_init:
                    init_data = json.loads(raw_init)
                    if init_data.get("type") == "auth":
                        token = init_data.get("token")
                        device_record = self.device_manager.verify_device_token(token)
                        if "capabilities" in init_data or "tools" in init_data:
                            init_caps = init_data.get("capabilities", init_data.get("tools"))
                            init_caps_explicit = True
                        if isinstance(init_data.get("state"), dict):
                            init_state = init_data.get("state")
            except Exception as e:
                logger.warning(f"Handshake error or timeout: {e}")

        if not device_record:
            logger.warning("Device connection rejected: Invalid or missing device token.")
            try:
                ws.send(json.dumps({
                    "v": 2,
                    "type": "error",
                    "code": "unauthorized",
                    "message": "Invalid or missing device token."
                }))
                ws.close(reason="Unauthorized")
            except Exception:
                pass
            return

        device_id = device_record["id"]
        user_id = device_record["user_id"]
        device_name = device_record["name"]

        if not device_record.get("approved", True):
            try:
                ws.send(json.dumps({
                    "v": 2,
                    "type": "error",
                    "code": "device_approval_required",
                    "message": "This device is awaiting approval from an existing device or email OTP."
                }))
                ws.close(reason="Device approval required")
            except Exception:
                pass
            return

        owner = self.db.get_user_by_id(user_id)
        if not owner or not owner.get("is_active", 1) or owner.get("gate_state", "active") != "active":
            gate_state = owner.get("gate_state", "revoked") if owner else "revoked"
            err_code = "approval_required" if gate_state == "approval_pending" else "verification_required"
            msg_text = "Approval required" if err_code == "approval_required" else "Verification required"
            logger.warning(f"Device connection rejected for gated user {user_id}: gate_state={gate_state}")
            try:
                ws.send(json.dumps({
                    "v": 2,
                    "type": "error",
                    "code": err_code,
                    "gate_state": gate_state,
                    "message": msg_text,
                }))
                try:
                    ws.close(reason=4003, message=err_code)
                except TypeError:
                    ws.close(reason=err_code)
            except Exception:
                pass
            return

        self._register_ws_session(
            device_id,
            user_id,
            ws,
            capabilities=init_caps,
            capabilities_explicit=init_caps_explicit,
            state=init_state,
        )
        logger.info(f"Device connected: '{device_name}' ({device_id}) for user {user_id}")

        try:
            ws.send(json.dumps({
                "v": 2,
                "type": "connected",
                "device_id": device_id,
                "device_name": device_name,
                "heartbeat_interval_s": self.heartbeat_interval_s,
                "server_time": time.time(),
            }))
        except Exception as e:
            logger.error(f"Failed to send connected handshake: {e}")
            return

        try:
            while True:
                raw_msg = ws.receive()
                if raw_msg is None:
                    break

                try:
                    msg = json.loads(raw_msg)
                except Exception:
                    continue

                with self._channel_lock:
                    self._device_last_hb[device_id] = time.time()

                msg_type = msg.get("type")

                if msg_type == "capabilities":
                    tools = msg.get("tools", msg.get("capabilities", []))
                    norm = normalize_capabilities(tools)
                    with self._channel_lock:
                        self._device_capabilities[device_id] = norm
                        self._capabilities_advertised[device_id] = True
                    self.device_manager.update_capabilities(device_id, norm)
                    ws.send(json.dumps({
                        "v": 2,
                        "type": "capabilities_ack",
                        "count": len(norm),
                    }))

                elif msg_type == "heartbeat":
                    hb_state = msg.get("state") if isinstance(msg.get("state"), dict) else None
                    if "capabilities" in msg or "tools" in msg:
                        norm = normalize_capabilities(msg.get("capabilities", msg.get("tools")))
                        with self._channel_lock:
                            self._device_capabilities[device_id] = norm
                            self._capabilities_advertised[device_id] = True
                        self.device_manager.update_capabilities(device_id, norm)
                    self.device_manager.update_heartbeat(device_id, status="online", state=hb_state)
                    ws.send(json.dumps({
                        "v": 2,
                        "type": "heartbeat_ack",
                        "timestamp": time.time(),
                    }))

                elif msg_type == "ack":
                    cmd_id = msg.get("id")
                    if cmd_id:
                        with self._channel_lock:
                            self._acked_commands.add(cmd_id)
                        self.db.update_command_log(cmd_id, status="acknowledged")

                elif msg_type == "result":
                    cmd_id = msg.get("id")
                    norm_status = _normalize_reply_status(msg.get("status"))
                    raw_result = msg.get("result") if "result" in msg else msg.get("output", {})
                    if not isinstance(raw_result, dict):
                        raw_result = {"message": str(raw_result)}
                    error_code = msg.get("error_code") or raw_result.get("error_code") or raw_result.get("error")
                    artifacts = msg.get("artifacts") if isinstance(msg.get("artifacts"), list) else []
                    result_str = json.dumps(raw_result)

                    self.db.update_command_log(
                        cmd_id,
                        status=norm_status,
                        result_json=result_str,
                        error_code=str(error_code or ""),
                    )

                    if cmd_id in self._pending_commands:
                        fut = self._pending_commands.pop(cmd_id)
                        resolved_payload = {
                            "id": cmd_id,
                            "status": norm_status,
                            "raw_status": msg.get("status", "ok"),
                            "result": raw_result,
                            "output": raw_result,
                            "error_code": error_code,
                            "artifacts": artifacts,
                        }
                        if not fut.done():
                            if self.loop and self.loop.is_running():
                                self.loop.call_soon_threadsafe(fut.set_result, resolved_payload)
                            else:
                                fut.set_result(resolved_payload)

        except Exception as e:
            logger.info(f"Device '{device_name}' connection ended: {e}")
        finally:
            with self._channel_lock:
                if self._connections.get(device_id) == ws:
                    del self._connections[device_id]
                    self._device_user_map.pop(device_id, None)
                    self._device_last_hb.pop(device_id, None)

            self.db.update_device_status(device_id, status="offline")
            logger.info(f"Device '{device_name}' ({device_id}) marked offline.")

    # -------------------------------------------------------------
    # DEVICE-AGNOSTIC ENVELOPE ROUTING & DISPATCH
    # -------------------------------------------------------------
    async def route_envelope(
        self,
        *,
        user_id: str,
        tool: str,
        params: Optional[Dict[str, Any]] = None,
        from_device: str = "cloud",
        to_device: Optional[str] = None,
        target_device_name: Optional[str] = None,
        cmd_id: Optional[str] = None,
        nonce: Optional[str] = None,
        confirmed: bool = False,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Route a standardized command envelope from any device/cloud to any user-owned target device.
        Returns canonical reply:
          {id, status: ok|error|denied|timeout|offline, result, error_code, artifacts[]}
        """
        params = dict(params or {})
        cid = str(cmd_id or uuid.uuid4())
        cmd_nonce = str(nonce or secrets.token_hex(12))
        tool_clean = (tool or "").strip()

        # 1. Check idempotency cache first
        now = time.time()
        with self._channel_lock:
            cached = self._idempotent_results.get(cid)
            if cached and (now - cached[0]) < 300.0:
                return dict(cached[1])

        if not self._check_and_record_nonce(cmd_nonce):
            return {
                "id": cid,
                "status": "denied",
                "result": {"message": "Duplicate command nonce rejected."},
                "error_code": "REPLAY_REJECTED",
                "artifacts": [],
            }

        # 2. User account & gate check
        owner = self.db.get_user_by_id(user_id)
        if not owner or not owner.get("is_active", 1) or owner.get("gate_state", "active") != "active":
            gate_state = owner.get("gate_state", "revoked") if owner else "revoked"
            err_code = "APPROVAL_REQUIRED" if gate_state == "approval_pending" else "VERIFICATION_REQUIRED"
            msg = "Approval required." if err_code == "APPROVAL_REQUIRED" else "Verification required."
            return {
                "id": cid,
                "status": "error",
                "result": {"message": msg},
                "error_code": err_code,
                "artifacts": [],
            }

        # 3. Verify sender device ownership when from_device != 'cloud'
        if from_device and from_device != "cloud":
            sender = self.db.get_device_by_id(from_device)
            if not sender or sender.get("user_id") != user_id:
                return {
                    "id": cid,
                    "status": "denied",
                    "result": {"message": "Sender device does not belong to this account."},
                    "error_code": "CROSS_USER_DENIED",
                    "artifacts": [],
                }

        # 4. Rate limit check
        if not self._check_rate_limit(user_id):
            return {
                "id": cid,
                "status": "denied",
                "result": {"message": "Rate limit exceeded. Please slow down."},
                "error_code": "RATE_LIMITED",
                "artifacts": [],
            }

        # 5. Cross-user check if explicit to_device was requested
        explicit_dev = None
        if to_device:
            explicit_dev = self.db.get_device_by_id(to_device)
            if not explicit_dev or explicit_dev.get("user_id") != user_id:
                return {
                    "id": cid,
                    "status": "denied",
                    "result": {"message": "Target device not found or belongs to another user."},
                    "error_code": "CROSS_USER_DENIED",
                    "artifacts": [],
                }
            if not explicit_dev.get("approved", True):
                return {
                    "id": cid,
                    "status": "denied",
                    "result": {"message": f"Device '{explicit_dev.get('name')}' is awaiting approval."},
                    "error_code": "DEVICE_NOT_APPROVED",
                    "artifacts": [],
                }

        # 6. Resolve target online device (no offline queue in v1)
        target_device = self.find_target_device(
            user_id,
            target_name=target_device_name,
            target_device_id=to_device,
            required_tool=tool_clean,
        )
        if not target_device:
            last_seen = explicit_dev.get("last_seen") if explicit_dev else None
            if last_seen is None:
                user_devs = self.device_manager.list_devices(user_id)
                if user_devs:
                    last_seen = max((d.get("last_seen") or 0) for d in user_devs) or None
            dev_label = explicit_dev.get("name") if explicit_dev else (target_device_name or "")
            if dev_label:
                msg = f"'{dev_label}' is currently offline."
                if last_seen:
                    ago_s = max(0, int(time.time() - float(last_seen)))
                    msg = f"'{dev_label}' is offline (last seen {ago_s}s ago)."
            else:
                msg = "No Windows device is currently online; target device is offline."
                if last_seen:
                    ago_s = max(0, int(time.time() - float(last_seen)))
                    msg = f"No Windows device is currently online; target device is offline (last seen {ago_s}s ago)."
            self.db.log_command(
                log_id=cid,
                user_id=user_id,
                device_id=to_device,
                action=tool_clean,
                params_json=json.dumps(params),
                status="offline",
                from_device=from_device,
                to_device=to_device or "",
                tool=tool_clean,
                error_code="DEVICE_OFFLINE",
                nonce=cmd_nonce,
            )
            return {
                "id": cid,
                "status": "offline",
                "result": {"message": msg, "last_seen": last_seen},
                "error_code": "DEVICE_OFFLINE",
                "last_seen": last_seen,
                "artifacts": [],
            }

        device_id = target_device["id"]
        device_name = target_device["name"]

        # 7. Check advertised capabilities (reject cleanly if device does not expose tool)
        tool_allowed, tool_schema = self.is_tool_advertised(device_id, tool_clean)
        if not tool_allowed:
            msg = f"Tool '{tool_clean}' is not available on '{device_name}'."
            self.db.log_command(
                log_id=cid,
                user_id=user_id,
                device_id=device_id,
                action=tool_clean,
                params_json=json.dumps(params),
                status="error",
                from_device=from_device,
                to_device=device_id,
                tool=tool_clean,
                error_code="TOOL_NOT_AVAILABLE",
                nonce=cmd_nonce,
            )
            return {
                "id": cid,
                "status": "error",
                "device_id": device_id,
                "device_name": device_name,
                "result": {"message": msg},
                "error_code": "TOOL_NOT_AVAILABLE",
                "artifacts": [],
            }

        # 8. Dangerous tool confirmation check
        danger_level = str((tool_schema or {}).get("danger_level") or "").lower()
        is_dangerous = (tool_clean.lower() in _DANGEROUS_TOOLS) or danger_level in ("high", "dangerous", "confirm")
        if is_dangerous and not confirmed:
            msg = f"'{tool_clean}' on '{device_name}' requires explicit confirmation before execution."
            self.db.log_command(
                log_id=cid,
                user_id=user_id,
                device_id=device_id,
                action=tool_clean,
                params_json=json.dumps(params),
                status="denied",
                from_device=from_device,
                to_device=device_id,
                tool=tool_clean,
                error_code="CONFIRMATION_REQUIRED",
                nonce=cmd_nonce,
            )
            return {
                "id": cid,
                "status": "denied",
                "device_id": device_id,
                "device_name": device_name,
                "requires_confirmation": True,
                "result": {"message": msg},
                "error_code": "CONFIRMATION_REQUIRED",
                "artifacts": [],
            }

        # 9. Dispatch over WS with configurable timeout & one retry on socket drop before ack
        eff_timeout = _get_tool_timeout(tool_clean, timeout)
        issued_at = time.time()
        expires_at = issued_at + eff_timeout
        envelope = {
            "v": 2,
            "type": "command",
            "id": cid,
            "user_id": user_id,
            "from_device": from_device or "cloud",
            "to_device": device_id,
            "device_id": device_id,
            "tool": tool_clean,
            "action": tool_clean,
            "params": params,
            "issued_at": issued_at,
            "expires_at": expires_at,
            "nonce": cmd_nonce,
            "requires_confirmation": is_dangerous and not confirmed,
        }

        self.db.log_command(
            log_id=cid,
            user_id=user_id,
            device_id=device_id,
            action=tool_clean,
            params_json=json.dumps(params),
            status="dispatched",
            from_device=from_device,
            to_device=device_id,
            tool=tool_clean,
            nonce=cmd_nonce,
        )

        current_loop = asyncio.get_running_loop()
        self.loop = current_loop

        last_err: Optional[Exception] = None
        for attempt in range(2):
            with self._channel_lock:
                ws = self._connections.get(device_id)
            if not ws:
                if attempt == 0:
                    await asyncio.sleep(0.25)
                    continue
                msg = f"Device '{device_name}' went offline before command dispatch."
                self.db.update_command_log(cid, status="offline", result_json=json.dumps({"message": msg}), error_code="DEVICE_OFFLINE")
                return {
                    "id": cid,
                    "status": "offline",
                    "device_id": device_id,
                    "device_name": device_name,
                    "result": {"message": msg},
                    "error_code": "DEVICE_OFFLINE",
                    "last_seen": target_device.get("last_seen"),
                    "artifacts": [],
                }

            fut = current_loop.create_future()
            self._pending_commands[cid] = fut
            try:
                ws.send(json.dumps(envelope))
                logger.info(f"[Dispatch] Sent '{tool_clean}' ({cid}) from={from_device} to='{device_name}'")
                res_payload = await asyncio.wait_for(fut, timeout=eff_timeout)
                raw_res_obj = (
                    res_payload["result"]
                    if "result" in res_payload and res_payload["result"] is not None
                    else res_payload.get("output", {})
                )
                if not isinstance(raw_res_obj, dict):
                    raw_res_obj = {"message": str(raw_res_obj)}
                reply = {
                    "id": cid,
                    "status": _normalize_reply_status(res_payload.get("status", "ok")),
                    "device_id": device_id,
                    "device_name": device_name,
                    "result": raw_res_obj,
                    "error_code": res_payload.get("error_code"),
                    "artifacts": res_payload.get("artifacts") or [],
                }
                with self._channel_lock:
                    self._idempotent_results[cid] = (time.time(), dict(reply))
                return reply
            except asyncio.TimeoutError:
                self._pending_commands.pop(cid, None)
                self.db.update_command_log(cid, status="timeout", error_code="TIMEOUT")
                err_msg = f"Command '{tool_clean}' on '{device_name}' timed out after {int(eff_timeout)}s."
                return {
                    "id": cid,
                    "status": "timeout",
                    "device_id": device_id,
                    "device_name": device_name,
                    "result": {"message": err_msg},
                    "error_code": "TIMEOUT",
                    "artifacts": [],
                }
            except Exception as exc:
                self._pending_commands.pop(cid, None)
                last_err = exc
                with self._channel_lock:
                    was_acked = cid in self._acked_commands
                if attempt == 0 and not was_acked:
                    await asyncio.sleep(0.25)
                    continue
                break

        err_msg = f"Failed to send command to '{device_name}': {last_err}"
        self.db.update_command_log(cid, status="error", result_json=str(last_err or ""), error_code="DISPATCH_FAILED")
        return {
            "id": cid,
            "status": "error",
            "device_id": device_id,
            "device_name": device_name,
            "result": {"message": err_msg},
            "error_code": "DISPATCH_FAILED",
            "artifacts": [],
        }

    async def dispatch_command(
        self,
        user_id: str,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        target_device_name: Optional[str] = None,
        timeout: Optional[float] = None,
        from_device: str = "cloud",
        to_device: Optional[str] = None,
        confirmed: bool = True,
    ) -> Dict[str, Any]:
        """
        Backward-compatible wrapper around route_envelope() for Agent Core & existing callers.
        Maps canonical status='ok' -> 'success' while preserving error_code, artifacts, and last_seen.
        """
        reply = await self.route_envelope(
            user_id=user_id,
            tool=action,
            params=params,
            from_device=from_device,
            to_device=to_device,
            target_device_name=target_device_name,
            confirmed=confirmed,
            timeout=timeout,
        )
        st = reply["status"]
        compat_status = "success" if st == "ok" else st
        res_obj = reply.get("result") if isinstance(reply.get("result"), dict) else {"message": str(reply.get("result") or "")}
        msg = res_obj.get("message") or f"{action} completed on {reply.get('device_name', 'device')}."
        compat_err = (
            "device_offline"
            if reply.get("error_code") == "DEVICE_OFFLINE"
            else (reply.get("error_code") or (res_obj.get("error") if compat_status != "success" else None))
        )
        return {
            "id": reply.get("id"),
            "status": compat_status,
            "envelope_status": st,
            "device_id": reply.get("device_id"),
            "device_name": reply.get("device_name"),
            "result": msg,
            "message": msg,
            "output": res_obj,
            "error": compat_err,
            "error_code": reply.get("error_code"),
            "artifacts": reply.get("artifacts") or [],
            "last_seen": reply.get("last_seen"),
        }

    def disconnect_device(self, device_id: str, reason: str = "revoked") -> bool:
        """Immediately disconnect a single revoked/denied device socket."""
        if not device_id:
            return False
        ws = None
        with self._channel_lock:
            ws = self._connections.pop(device_id, None)
            self._device_user_map.pop(device_id, None)
            self._device_last_hb.pop(device_id, None)
            self._device_capabilities.pop(device_id, None)
            self._capabilities_advertised.pop(device_id, None)
        if ws:
            try:
                ws.send(json.dumps({
                    "v": 2,
                    "type": "revoked",
                    "code": reason,
                    "message": "Device access has been revoked."
                }))
            except Exception:
                pass
            try:
                ws.close(reason=1008, message=reason)
            except TypeError:
                try:
                    ws.close(reason=reason)
                except Exception:
                    pass
            except Exception:
                pass
            return True
        return False

    def disconnect_user(self, user_id: str, reason: str = "revoked") -> int:
        """Immediately disconnect all active device WebSockets for user_id."""
        if not user_id:
            return 0
        closed = 0
        sockets_to_close = []
        with self._channel_lock:
            dev_ids = [did for did, uid in self._device_user_map.items() if uid == user_id]
            for did in dev_ids:
                ws = self._connections.pop(did, None)
                self._device_user_map.pop(did, None)
                self._device_last_hb.pop(did, None)
                if ws:
                    sockets_to_close.append((did, ws))
        for did, ws in sockets_to_close:
            try:
                ws.send(json.dumps({
                    "v": 2,
                    "type": "error",
                    "code": reason,
                    "message": "Session terminated by server."
                }))
            except Exception:
                pass
            try:
                ws.close(reason=4003, message=reason)
            except TypeError:
                try:
                    ws.close(reason=reason)
                except Exception:
                    pass
            except Exception:
                pass
            try:
                self.db.update_device_status(did, status="offline")
            except Exception:
                pass
            closed += 1
        return closed
