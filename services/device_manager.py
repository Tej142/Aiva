import hashlib
import json
import os
import secrets
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from core.shared.logger import get_logger
from services.database_service import DatabaseService

logger = get_logger("DeviceManager")


def normalize_capabilities(raw_caps: Any) -> List[Dict[str, Any]]:
    """Normalize advertised tool schemas into [{name, description, params, danger_level}]."""
    if not raw_caps:
        return []
    if isinstance(raw_caps, str):
        try:
            raw_caps = json.loads(raw_caps)
        except Exception:
            return []
    if not isinstance(raw_caps, list):
        return []

    out: List[Dict[str, Any]] = []
    seen = set()
    for item in raw_caps:
        if isinstance(item, str):
            name = item.strip()
            if not name or name in seen:
                continue
            seen.add(name)
            out.append({
                "name": name,
                "description": "",
                "params": {"type": "object", "properties": {}},
                "danger_level": "low",
            })
        elif isinstance(item, dict):
            name = str(item.get("name") or item.get("tool") or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            params = item.get("params") or item.get("parameters") or {"type": "object", "properties": {}}
            if not isinstance(params, dict):
                params = {"type": "object", "properties": {}}
            danger = str(item.get("danger_level") or item.get("risk") or "low").strip().lower()
            if danger not in ("read", "low", "medium", "high", "dangerous", "confirm"):
                danger = "low"
            out.append({
                "name": name,
                "description": str(item.get("description") or "").strip(),
                "params": params,
                "danger_level": danger,
            })
    return out


class DeviceManager:
    def __init__(self, db: Optional[DatabaseService] = None):
        self.db = db or DatabaseService()

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @property
    def offline_timeout_s(self) -> float:
        try:
            return max(5.0, float(os.getenv("AIVA_DEVICE_OFFLINE_S", "30")))
        except (TypeError, ValueError):
            return 30.0

    def register_device(
        self,
        user_id: str,
        name: str,
        platform: str = "windows",
        app_version: str = "1.0.0",
        capabilities: Optional[List[Dict[str, Any]]] = None,
        state: Optional[Dict[str, Any]] = None,
        approved: bool = True,
        approved_by_device_id: str = "",
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """
        Creates a new device registration for a user, generates a long-lived cryptographically
        secure device token, stores its hash, and returns the device details with the raw token once.
        """
        if not user_id:
            return False, "User ID is required.", None

        name = name.strip() if name else "My Windows PC"
        platform = platform.strip().lower() if platform else "windows"

        device_id = str(uuid.uuid4())
        raw_token = f"aiva_dev_{secrets.token_hex(24)}"
        token_hash = self.hash_token(raw_token)
        norm_caps = normalize_capabilities(capabilities)
        clean_state = state if isinstance(state, dict) else {}

        try:
            device = self.db.create_device(
                device_id=device_id,
                user_id=user_id,
                name=name,
                platform=platform,
                app_version=app_version,
                device_token_hash=token_hash,
                capabilities_json=json.dumps(norm_caps),
                state_json=json.dumps(clean_state),
                approved=1 if approved else 0,
                approved_by_device_id=approved_by_device_id or "",
            )
            approval = None
            if not approved:
                approval = self.db.create_device_approval(
                    approval_id=str(uuid.uuid4()),
                    user_id=user_id,
                    device_id=device_id,
                    device_name=name,
                    platform=platform,
                    expires_at=time.time() + 900.0,
                )
            logger.info(
                f"Registered new device '{name}' ({device_id}) platform={platform} "
                f"approved={approved} for user {user_id}"
            )
            return True, (
                "Device registered successfully."
                if approved
                else "Device registered and awaiting approval from an existing device or email OTP."
            ), {
                "device": device,
                "device_token": raw_token,
                "requires_approval": not approved,
                "approval": approval,
            }
        except Exception as e:
            logger.error(f"Failed to register device: {e}")
            return False, f"Failed to register device: {str(e)}", None

    def verify_device_token(self, raw_token: str) -> Optional[Dict[str, Any]]:
        """
        Verifies a raw device token against the database.
        Returns the device record dict if valid, else None.
        """
        if not raw_token or not raw_token.startswith("aiva_dev_"):
            return None

        token_hash = self.hash_token(raw_token.strip())
        return self.db.get_device_by_token_hash(token_hash)

    def list_devices(self, user_id: str) -> List[Dict[str, Any]]:
        self.mark_stale_devices_offline()
        return self.db.list_devices_for_user(user_id)

    def get_device(self, device_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        dev = self.db.get_device_by_id(device_id)
        if not dev:
            return None
        if user_id and dev.get("user_id") != user_id:
            return None
        return dev

    def rename_device(self, device_id: str, user_id: str, new_name: str) -> Tuple[bool, str]:
        if not new_name or not new_name.strip():
            return False, "Device name cannot be empty."

        success = self.db.rename_device(device_id=device_id, user_id=user_id, new_name=new_name.strip())
        if success:
            return True, "Device renamed successfully."
        return False, "Device not found or not owned by user."

    def revoke_device(self, device_id: str, user_id: str) -> Tuple[bool, str]:
        success = self.db.delete_device(device_id=device_id, user_id=user_id)
        if success:
            logger.info(f"Revoked device {device_id} for user {user_id}")
            return True, "Device revoked successfully."
        return False, "Device not found or not owned by user."

    def approve_device(self, user_id: str, device_id: str, approved_by_device_id: str = "") -> Tuple[bool, str]:
        dev = self.get_device(device_id, user_id=user_id)
        if not dev:
            return False, "Device not found."
        self.db.set_device_approved(device_id, user_id, approved=True, approved_by_device_id=approved_by_device_id)
        self.db.resolve_device_approval(user_id, device_id, "approved", approved_by_device_id=approved_by_device_id)
        return True, f"Device '{dev.get('name')}' approved."

    def deny_device(self, user_id: str, device_id: str, denied_by_device_id: str = "") -> Tuple[bool, str]:
        dev = self.get_device(device_id, user_id=user_id)
        if not dev:
            return False, "Device not found."
        self.db.resolve_device_approval(user_id, device_id, "denied", approved_by_device_id=denied_by_device_id)
        self.db.delete_device(device_id, user_id)
        return True, f"Device '{dev.get('name')}' denied and removed."

    def update_capabilities(self, device_id: str, capabilities: Any) -> List[Dict[str, Any]]:
        norm = normalize_capabilities(capabilities)
        self.db.update_device_capabilities(device_id, json.dumps(norm))
        return norm

    def update_heartbeat(
        self,
        device_id: str,
        status: str = "online",
        state: Optional[Dict[str, Any]] = None,
    ):
        state_json = json.dumps(state) if isinstance(state, dict) else None
        self.db.update_device_status(
            device_id=device_id,
            status=status,
            last_seen=time.time(),
            state_json=state_json,
        )

    def mark_stale_devices_offline(self) -> List[str]:
        cutoff = time.time() - self.offline_timeout_s
        return self.db.mark_stale_devices_offline(cutoff)
