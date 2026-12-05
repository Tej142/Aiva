"""Short-lived HMAC-signed artifact upload/storage/download service with 24h auto-purge."""

import hashlib
import hmac
import os
import re
import time
import uuid
from typing import Any, Dict, Optional, Tuple

from core.shared.config_loader import ensure_dir, get_path
from core.shared.logger import get_logger
from services.database_service import DatabaseService

logger = get_logger("ArtifactService")

ALLOWED_ARTIFACT_MIMES = frozenset({
    "image/jpeg",
    "image/jpg",
    "image/webp",
    "image/png",
    "application/pdf",
    "text/plain",
    "application/octet-stream",
})

_EXT_BY_MIME = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/png": ".png",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "application/octet-stream": ".bin",
}

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


class ArtifactService:
    """Manages per-user temporary binary artifacts (screenshots, sent files) with signed URLs."""

    def __init__(self, db: Optional[DatabaseService] = None, storage_dir: Optional[str] = None):
        self.db = db or DatabaseService()
        if storage_dir:
            os.makedirs(storage_dir, exist_ok=True)
            self.storage_dir = storage_dir
        else:
            self.storage_dir = str(get_path("storage", "artifacts"))
            os.makedirs(self.storage_dir, exist_ok=True)

    @property
    def signing_secret(self) -> str:
        return (
            os.getenv("AIVA_ARTIFACT_SIGNING_SECRET", "").strip()
            or os.getenv("JWT_SECRET", "").strip()
            or "aiva_fallback_development_secret_change_in_production"
        )

    @property
    def ttl_seconds(self) -> int:
        try:
            hours = float(os.getenv("AIVA_ARTIFACT_TTL_HOURS", "24"))
            return max(60, int(hours * 3600))
        except (TypeError, ValueError):
            return 24 * 3600

    @property
    def max_bytes(self) -> int:
        try:
            return max(1024, int(os.getenv("AIVA_ARTIFACT_MAX_BYTES", str(15 * 1024 * 1024))))
        except (TypeError, ValueError):
            return 15 * 1024 * 1024

    def _sign(self, artifact_id: str, user_id: str, device_id: str, op: str, exp: int, mime_type: str = "") -> str:
        msg = f"{op}:{artifact_id}:{user_id}:{device_id}:{exp}:{mime_type}".encode("utf-8")
        return hmac.new(self.signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    def create_signed_upload_ticket(
        self,
        *,
        user_id: str,
        device_id: str,
        filename: str,
        mime_type: str = "image/jpeg",
        expires_in_s: int = 300,
    ) -> Dict[str, Any]:
        mime = (mime_type or "application/octet-stream").strip().lower()
        if mime not in ALLOWED_ARTIFACT_MIMES:
            raise ValueError(f"Unsupported artifact mime_type '{mime}'.")

        artifact_id = str(uuid.uuid4())
        safe_name = _SAFE_NAME_RE.sub("_", os.path.basename(filename or f"artifact{_EXT_BY_MIME.get(mime, '.bin')}"))[:120]
        if not safe_name:
            safe_name = f"artifact{_EXT_BY_MIME.get(mime, '.bin')}"
        exp = int(time.time()) + max(30, min(int(expires_in_s), 3600))
        sig = self._sign(artifact_id, user_id, device_id, "upload", exp, mime)
        return {
            "artifact_id": artifact_id,
            "filename": safe_name,
            "mime_type": mime,
            "expires_at": exp,
            "upload_path": (
                f"/api/artifacts/{artifact_id}/upload"
                f"?uid={user_id}&did={device_id}&exp={exp}&mime={mime}&name={safe_name}&sig={sig}"
            ),
            "sig": sig,
        }

    def verify_upload_ticket(
        self,
        *,
        artifact_id: str,
        user_id: str,
        device_id: str,
        exp: int,
        mime_type: str,
        sig: str,
    ) -> bool:
        if not artifact_id or not user_id or not sig:
            return False
        if int(time.time()) > int(exp):
            return False
        expected = self._sign(artifact_id, user_id, device_id, "upload", int(exp), mime_type.strip().lower())
        return hmac.compare_digest(expected, sig.strip())

    def create_signed_download_path(self, artifact_id: str, user_id: str, expires_in_s: int = 3600) -> str:
        exp = int(time.time()) + max(60, min(int(expires_in_s), 86400))
        sig = self._sign(artifact_id, user_id, "", "download", exp, "")
        return f"/api/artifacts/{artifact_id}?uid={user_id}&exp={exp}&sig={sig}"

    def verify_download_signature(self, artifact_id: str, user_id: str, exp: int, sig: str) -> bool:
        if not artifact_id or not user_id or not sig:
            return False
        if int(time.time()) > int(exp):
            return False
        expected = self._sign(artifact_id, user_id, "", "download", int(exp), "")
        return hmac.compare_digest(expected, sig.strip())

    def store_artifact_bytes(
        self,
        *,
        artifact_id: Optional[str],
        user_id: str,
        device_id: str,
        filename: str,
        mime_type: str,
        data: bytes,
    ) -> Dict[str, Any]:
        mime = (mime_type or "application/octet-stream").strip().lower()
        if mime not in ALLOWED_ARTIFACT_MIMES:
            raise ValueError(f"Unsupported artifact mime_type '{mime}'.")
        if not data:
            raise ValueError("Empty artifact payload.")
        if len(data) > self.max_bytes:
            raise ValueError(f"Artifact exceeds maximum allowed size ({self.max_bytes} bytes).")

        aid = artifact_id or str(uuid.uuid4())
        safe_name = _SAFE_NAME_RE.sub("_", os.path.basename(filename or f"artifact{_EXT_BY_MIME.get(mime, '.bin')}"))[:120]
        ext = os.path.splitext(safe_name)[1] or _EXT_BY_MIME.get(mime, ".bin")
        user_dir = os.path.join(self.storage_dir, _SAFE_NAME_RE.sub("_", user_id))
        os.makedirs(user_dir, exist_ok=True)
        dest_path = os.path.abspath(os.path.join(user_dir, f"{aid}{ext}"))
        if not dest_path.startswith(os.path.abspath(user_dir)):
            raise ValueError("Invalid artifact path.")

        with open(dest_path, "wb") as f:
            f.write(data)

        sha256 = hashlib.sha256(data).hexdigest()
        expires_at = time.time() + self.ttl_seconds
        record = self.db.create_artifact(
            artifact_id=aid,
            user_id=user_id,
            device_id=device_id,
            filename=safe_name,
            mime_type=mime,
            file_path=dest_path,
            size_bytes=len(data),
            sha256=sha256,
            expires_at=expires_at,
        )
        record["url"] = f"/api/artifacts/{aid}"
        record["signed_url"] = self.create_signed_download_path(aid, user_id)
        return record

    def get_artifact_for_user(self, artifact_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        rec = self.db.get_artifact(artifact_id, user_id=user_id)
        if not rec:
            return None
        if rec.get("expires_at", 0) <= time.time():
            self._delete_record_and_file(rec)
            return None
        if not os.path.exists(rec["file_path"]):
            return None
        return rec

    def read_artifact_bytes(self, artifact_id: str, user_id: str) -> Optional[Tuple[Dict[str, Any], bytes]]:
        rec = self.get_artifact_for_user(artifact_id, user_id)
        if not rec:
            return None
        with open(rec["file_path"], "rb") as f:
            return rec, f.read()

    def _delete_record_and_file(self, rec: Dict[str, Any]) -> None:
        try:
            fp = rec.get("file_path")
            if fp and os.path.exists(fp):
                os.remove(fp)
        except Exception as err:
            logger.warning(f"Failed deleting artifact file: {err}")
        try:
            self.db.delete_artifact(rec["id"])
        except Exception as err:
            logger.warning(f"Failed deleting artifact DB row: {err}")

    def purge_expired_artifacts(self) -> int:
        expired = self.db.list_expired_artifacts()
        count = 0
        for rec in expired:
            self._delete_record_and_file(rec)
            count += 1
        if count:
            logger.info(f"[Artifacts] Purged {count} expired artifact(s)")
        return count
