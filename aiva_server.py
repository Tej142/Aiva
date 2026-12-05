import asyncio
import re
import sys
import threading

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

import base64
import hashlib
import os
import json
import queue
import time
from functools import wraps
from typing import Any, Dict, Optional, Tuple
from flask import Flask, request, jsonify, send_from_directory, make_response, send_file, redirect, Response, stream_with_context, abort
from flask_cors import CORS
from flask_sock import Sock

from core.agent import is_agent_core_enabled
from core.agent.shaper import normalize_sources, pop_complete_sentences, shape_response, split_sentences
from core.agent.telemetry import TelemetryRecorder, log_agent
from core.memory import MemoryEngine
from core.runtime.kernel import AIVAKernel
from services.database_service import DatabaseService
from services.auth_service import AuthService
from services.device_manager import DeviceManager
from services.device_channel import DeviceChannel
from services.artifact_service import ArtifactService
from services.whatsapp_config import get_wa_config, is_admin_user, mask_phone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UI_DIR = os.path.join(BASE_DIR, "ui")
SITE_DIR = os.path.join(BASE_DIR, "site")
DOWNLOADS_DIR = os.path.join(BASE_DIR, "storage", "downloads")

app = Flask(__name__, static_folder=UI_DIR)
CORS(app, supports_credentials=True)
sock = Sock(app)

# =====================================================================
# DATABASE, AUTH & DEVICE SERVICES
# =====================================================================
db = DatabaseService()
auth_service = AuthService(db)
device_manager = DeviceManager(db)
device_channel = DeviceChannel(db, device_manager)
artifact_service = ArtifactService(db)

_fallback_memory_engine = None
_memory_engine_lock = threading.RLock()
_fallback_discovery_store = None
_discovery_store_lock = threading.RLock()
_hud_ws_clients = {}
_hud_ws_lock = threading.RLock()
_gate_cache: Dict[str, Tuple[int, float, Optional[Dict[str, Any]]]] = {}
_gate_cache_lock = threading.RLock()
_GATE_CACHE_TTL_SEC = 1.5

_GATE_EXEMPT_EXACT = frozenset({
    "/",
    "/index.html",
    "/styles.css",
    "/app.js",
    "/favicon.svg",
    "/latest.json",
    "/releases.json",
    "/api/releases/latest",
    "/health",
    "/api/status",
    "/alexa",
    "/download/windows-agent",
    "/download/agent",
    "/api/auth/register",
    "/api/auth/login",
    "/api/auth/verify-otp",
    "/api/auth/refresh",
    "/api/auth/logout",
    "/api/auth/me",
    "/api/whatsapp/link/start",
    "/api/whatsapp/link/verify-outbound",
    "/api/whatsapp/link/status",
    "/api/whatsapp/status",
    "/ws/hud",
})


def invalidate_user_gate_cache(user_id: Optional[str] = None) -> None:
    """Immediately invalidate short-lived user verification gate cache."""
    with _gate_cache_lock:
        if user_id:
            _gate_cache.pop(user_id, None)
        else:
            _gate_cache.clear()


def _get_cached_user_state(user_id: str) -> Optional[Dict[str, Any]]:
    """Short-TTL (1.5s) user gate lookup, scoped cleanly to current db instance."""
    now = time.time()
    cur_db_id = id(db)
    with _gate_cache_lock:
        cached = _gate_cache.get(user_id)
        if cached and cached[0] == cur_db_id and now < cached[1]:
            return cached[2]

    user = db.get_user_by_id(user_id)
    state = (
        {
            "is_active": int(user.get("is_active", 1)),
            "gate_state": user.get("gate_state", "active"),
            "token_version": int(user.get("token_version", 1) or 1),
            "email": user.get("email", ""),
        }
        if user
        else None
    )
    with _gate_cache_lock:
        _gate_cache[user_id] = (cur_db_id, now + _GATE_CACHE_TTL_SEC, state)
    return state


def disconnect_hud_user(user_id: str, reason: str = "revoked") -> int:
    """Immediately close all open HUD WebSockets for user_id and their device sockets."""
    if not user_id:
        return 0
    closed = 0
    with _hud_ws_lock:
        conns = list(_hud_ws_clients.pop(user_id, set()))
    for ws in conns:
        try:
            ws.send(json.dumps({"type": "session_revoked", "reason": reason}))
        except Exception:
            pass
        try:
            ws.close()
        except Exception:
            pass
        closed += 1
    if device_channel:
        closed += device_channel.disconnect_user(user_id, reason=reason)
    return closed


def invalidate_user_sessions(user_id: str, reason: str = "revoked") -> None:
    """Clear gate cache and drop active HUD + Device sockets for user_id."""
    invalidate_user_gate_cache(user_id)
    disconnect_hud_user(user_id, reason=reason)


def _get_memory_engine() -> MemoryEngine:
    """Return active kernel's MemoryEngine or a lazily cached engine bound to current `db`."""
    global _fallback_memory_engine
    if kernel and getattr(kernel, "memory_engine", None) and kernel.memory_engine.db is db:
        return kernel.memory_engine
    with _memory_engine_lock:
        if _fallback_memory_engine is None or _fallback_memory_engine.db is not db:
            _fallback_memory_engine = MemoryEngine(db=db, start_worker=False)
        return _fallback_memory_engine


def _get_discovery_store():
    """Return active kernel's DiscoveryStore or a lazily cached store bound to current `db`."""
    global _fallback_discovery_store
    if kernel and getattr(kernel, "discovery_store", None) and kernel.discovery_store.db is db:
        return kernel.discovery_store
    with _discovery_store_lock:
        if _fallback_discovery_store is None or _fallback_discovery_store.db is not db:
            from core.discovery.store import DiscoveryStore
            _fallback_discovery_store = DiscoveryStore(db)
        return _fallback_discovery_store


def _get_telemetry_recorder() -> TelemetryRecorder:
    """Return active kernel's TelemetryRecorder or one bound to current `db`."""
    if kernel and getattr(kernel, "telemetry", None) and kernel.telemetry.db is db:
        return kernel.telemetry
    return TelemetryRecorder(db)


def _infer_legacy_tier(route: str) -> int:
    """Map legacy input_handler route names onto T0/T1/T2 telemetry tiers."""
    r = str(route or "").lower()
    if any(k in r for k in ("research", "web", "browser", "goal", "dag")):
        return 2
    if r in ("device", "shortcut", "exit", "task", "action", "vision"):
        return 0
    return 1


async def _synthesize_tts_chunk(text: str):
    """Synthesize a clean speech chunk into base64 MP3 bytes without blocking stream delivery."""
    clean_tts = _clean_for_speech(text)
    if not clean_tts:
        return None
    try:
        vs = getattr(kernel, "voice_service", None) if kernel else None
        if vs is None:
            return None
        if hasattr(vs, "generate_tts_audio"):
            audio_bytes = await asyncio.wait_for(vs.generate_tts_audio(clean_tts), timeout=6.0)
        elif hasattr(vs, "_generate_edge_tts_bytes"):
            from services.voice_service import (
                _has_telugu_script, VOICE_MOHAN, VOICE_PRABHAT,
                RATE_PRABHAT, RATE_MOHAN, PITCH_PRABHAT, PITCH_MOHAN,
            )
            tel = _has_telugu_script(clean_tts)
            audio_bytes = await asyncio.wait_for(
                vs._generate_edge_tts_bytes(
                    clean_tts,
                    VOICE_MOHAN if tel else VOICE_PRABHAT,
                    RATE_MOHAN if tel else RATE_PRABHAT,
                    PITCH_MOHAN if tel else PITCH_PRABHAT,
                ),
                timeout=6.0,
            )
        else:
            return None
        if audio_bytes:
            return base64.b64encode(audio_bytes).decode("utf-8")
    except Exception as err:
        log_agent("tts_chunk", 0.0, "warn", err=type(err).__name__)
    return None


def _deliver_to_hud(user_id: str, payload: dict) -> bool:
    """Push proactive reminder, briefing, or background workflow notifications over open HUD WebSockets."""
    delivered = False
    msg_type = (payload or {}).get("type") or "memory_notification"
    msg_json = json.dumps({**(payload or {}), "type": msg_type})
    with _hud_ws_lock:
        conns = list(_hud_ws_clients.get(user_id, set()))
        dead = []
        for ws in conns:
            try:
                ws.send(msg_json)
                delivered = True
            except Exception:
                dead.append(ws)
        for ws in dead:
            _hud_ws_clients.get(user_id, set()).discard(ws)

    # Also notify any online Windows agent sockets owned by user_id
    if device_channel:
        with device_channel._channel_lock:
            for dev_id, ws in list(device_channel._connections.items()):
                if device_channel._device_user_map.get(dev_id) == user_id:
                    try:
                        ws.send(msg_json)
                        delivered = True
                    except Exception:
                        pass
    return delivered


def get_authenticated_user():
    """Extract and verify user from Bearer header, cookie, device token, checking active/token_version."""
    auth_header = request.headers.get("Authorization", "")
    token = None
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    elif "aiva_access_token" in request.cookies:
        token = request.cookies.get("aiva_access_token")

    if token:
        payload = auth_service.verify_access_token(token)
        if payload:
            user_id = payload.get("sub")
            if user_id:
                user = db.get_user_by_id(user_id)
                if user and user.get("is_active", 1) and user.get("gate_state", "active") not in ("blocked", "revoked"):
                    if "tv" in payload:
                        try:
                            if int(payload["tv"]) != int(user.get("token_version", 1) or 1):
                                return None
                        except (TypeError, ValueError):
                            return None
                    user = dict(user)
                    user["_auth_device_id"] = payload.get("did") or ""
                    user["_otp_at"] = payload.get("otp_at")
                    return user

    # Fallback 1: Device token header
    device_token = request.headers.get("X-Device-Token") or request.args.get("device_token")
    if device_token:
        device = device_manager.verify_device_token(device_token)
        if device and device.get("user_id") and device.get("approved", True):
            user = db.get_user_by_id(device["user_id"])
            if user and user.get("is_active", 1) and user.get("gate_state", "active") not in ("blocked", "revoked"):
                user = dict(user)
                user["_auth_device_id"] = device["id"]
                return user

    return None


@app.before_request
def _enforce_verification_gate():
    """
    Central server-side verification gate middleware.
    Authenticated users whose gate_state != 'active' receive HTTP 403
    ('verification_required' or 'approval_required') across protected endpoints.
    """
    if request.method == "OPTIONS":
        return None
    path = request.path or "/"
    if path in _GATE_EXEMPT_EXACT:
        return None
    if path.startswith("/internal/"):
        return None
    # Static HUD asset routes (/<path:filename>) do not begin with /api/, /discovery/, /ws/, /command
    if (
        not path.startswith("/api/")
        and not path.startswith("/discovery/")
        and not path.startswith("/ws/")
        and path not in ("/command", "/alexa")
    ):
        return None

    user = get_authenticated_user()
    if not user:
        return None  # Let @require_auth handle 401

    state = _get_cached_user_state(user["id"])
    if not state or not state.get("is_active", 1) or state.get("gate_state") in ("blocked", "revoked"):
        return jsonify({
            "status": "error",
            "error": "account_revoked",
            "code": "verification_required",
            "gate_state": state.get("gate_state", "revoked") if state else "revoked",
            "message": "Account access is blocked or revoked.",
        }), 403

    gate_state = state.get("gate_state", "active")
    if gate_state != "active":
        code = "approval_required" if gate_state == "approval_pending" else "verification_required"
        msg = (
            "Your account is pending owner approval."
            if code == "approval_required"
            else "WhatsApp verification required before using AIVA."
        )
        return jsonify({
            "status": "error",
            "error": code,
            "code": code,
            "gate_state": gate_state,
            "message": msg,
        }), 403
    return None


def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        user = get_authenticated_user()
        if not user:
            return jsonify({"status": "error", "message": "Authentication required. Please log in."}), 401
        return f(user, *args, **kwargs)
    return decorated

# =====================================================================
# GLOBAL KERNEL & ASYNC THREAD RUNNER
# =====================================================================
kernel = None
kernel_loop = None
kernel_thread = None


def _clean_for_speech(text: str) -> str:
    """Clean markdown, emoji, and formatting so speech delivery is natural and crisp."""
    from services.voice_service import sanitize_for_speech
    return sanitize_for_speech(text)


def build_alexa_response(speech_text: str, should_end_session: bool = False, reprompt_text: str = None) -> dict:
    """Constructs a valid Alexa Skills Kit JSON response."""
    clean_speech = _clean_for_speech(speech_text)
    resp = {
        "version": "1.0",
        "response": {
            "outputSpeech": {
                "type": "PlainText",
                "text": clean_speech
            },
            "shouldEndSession": should_end_session
        }
    }
    if not should_end_session and reprompt_text:
        resp["response"]["reprompt"] = {
            "outputSpeech": {
                "type": "PlainText",
                "text": _clean_for_speech(reprompt_text)
            }
        }
    return resp


def run_async(coro, timeout: float = 25.0):
    """Executes a coroutine on the background AIVA kernel event loop."""
    if kernel_loop is None or not kernel_loop.is_running():
        raise RuntimeError("AIVA Kernel event loop is not running.")
    future = asyncio.run_coroutine_threadsafe(coro, kernel_loop)
    return future.result(timeout=timeout)



# =====================================================================
# PUBLIC DOWNLOAD WEBSITE & RELEASE MANIFEST
# =====================================================================
_PUBLIC_SITE_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "font-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)
_release_hash_cache: Dict[str, Tuple[float, int, str]] = {}
_release_hash_lock = threading.RLock()


def _format_file_size(num_bytes: int) -> str:
    """Format byte count into a clean human-readable MB/GB label."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


def _compute_cached_file_stats(file_path: str) -> Tuple[int, str]:
    """Compute (size_bytes, sha256) with mtime+size caching."""
    stat = os.stat(file_path)
    mtime = stat.st_mtime
    size_bytes = stat.st_size
    with _release_hash_lock:
        cached = _release_hash_cache.get(file_path)
        if cached and cached[0] == mtime and cached[1] == size_bytes:
            return size_bytes, cached[2]

    digest = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    sha256 = digest.hexdigest()
    with _release_hash_lock:
        _release_hash_cache[file_path] = (mtime, size_bytes, sha256)
    return size_bytes, sha256


def _get_release_manifest() -> Dict[str, Any]:
    """Load storage/downloads/latest.json or dynamically compute metadata from binaries."""
    manifest_path = os.path.join(DOWNLOADS_DIR, "latest.json")
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("platforms"), dict):
                return data
        except Exception:
            pass

    win_candidates = [
        ("AIVA-Setup.exe", os.path.join(DOWNLOADS_DIR, "AIVA-Setup.exe")),
        ("AIVA-Device-Agent-Setup-1.0.0.exe", os.path.join(DOWNLOADS_DIR, "AIVA-Device-Agent-Setup-1.0.0.exe")),
    ]
    win_entry: Dict[str, Any] = {
        "platform": "windows",
        "name": "AIVA for Windows",
        "version": None,
        "filename": None,
        "url": None,
        "size_bytes": None,
        "size_human": None,
        "sha256": None,
        "release_date": None,
        "requirements": "Windows 10 and 11",
        "notes": "Voice control, persistent memory, remote laptop access, and WhatsApp bridge.",
    }
    for fname, fpath in win_candidates:
        if os.path.isfile(fpath):
            size_bytes, sha256 = _compute_cached_file_stats(fpath)
            win_entry.update({
                "version": "1.0.0",
                "filename": fname,
                "url": f"/downloads/{fname}",
                "size_bytes": size_bytes,
                "size_human": _format_file_size(size_bytes),
                "sha256": sha256,
                "release_date": time.strftime("%Y-%m-%d", time.gmtime(os.path.getmtime(fpath))),
            })
            break

    apk_candidates = [
        ("AIVA-Android.apk", os.path.join(DOWNLOADS_DIR, "AIVA-Android.apk")),
        ("AIVA.apk", os.path.join(DOWNLOADS_DIR, "AIVA.apk")),
    ]
    android_entry: Dict[str, Any] = {
        "platform": "android",
        "name": "AIVA for Android",
        "version": None,
        "filename": None,
        "url": None,
        "size_bytes": None,
        "size_human": None,
        "sha256": None,
        "release_date": None,
        "requirements": "Android 8.0 and up",
        "notes": "The Android app is on its way.",
    }
    for fname, fpath in apk_candidates:
        if os.path.isfile(fpath):
            size_bytes, sha256 = _compute_cached_file_stats(fpath)
            android_entry.update({
                "version": "1.0.0",
                "filename": fname,
                "url": f"/downloads/{fname}",
                "size_bytes": size_bytes,
                "size_human": _format_file_size(size_bytes),
                "sha256": sha256,
                "release_date": time.strftime("%Y-%m-%d", time.gmtime(os.path.getmtime(fpath))),
                "notes": "Talk to AIVA and control your laptop from your Android phone.",
            })
            break

    return {
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platforms": {
            "windows": win_entry,
            "android": android_entry,
        },
    }


@app.after_request
def _apply_security_and_cache_headers(response):
    """Apply hardened security headers and static cache headers."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")

    path = request.path or "/"
    if request.endpoint in ("index", "static_files"):
        response.headers.setdefault("Content-Security-Policy", _PUBLIC_SITE_CSP)

    if path.startswith("/fonts/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif path in ("/", "/index.html", "/api/releases/latest", "/latest.json", "/releases.json"):
        response.headers["Cache-Control"] = "no-cache"
    elif path in ("/styles.css", "/app.js", "/favicon.svg"):
        response.headers["Cache-Control"] = "public, max-age=3600"
    elif path.startswith("/downloads/") or path in ("/download/windows-agent", "/download/agent"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/", methods=["GET"])
def index():
    """Serve the public AIVA Download Website."""
    return send_from_directory(SITE_DIR, "index.html")


@app.route("/api/releases/latest", methods=["GET"])
@app.route("/latest.json", methods=["GET"])
@app.route("/releases.json", methods=["GET"])
def latest_releases_manifest():
    """Return dynamic release metadata (version, size, SHA-256, URLs) for Windows and Android."""
    manifest = _get_release_manifest()
    platform = (request.args.get("platform") or "").strip().lower()
    if platform in ("windows", "android"):
        entry = (manifest.get("platforms") or {}).get(platform)
        if not entry:
            return jsonify({"error": f"Unknown platform: {platform}"}), 404
        return jsonify(entry)
    return jsonify(manifest)


@app.route("/downloads/<path:filename>", methods=["GET"])
def download_release_artifact(filename):
    """Serve versioned release binaries safely from storage/downloads."""
    safe_name = os.path.basename(filename or "")
    if not safe_name or safe_name != filename:
        abort(404)
    allowed_exts = (".exe", ".apk", ".sha256")
    lower_name = safe_name.lower()
    if not lower_name.endswith(allowed_exts):
        abort(404)
    file_path = os.path.join(DOWNLOADS_DIR, safe_name)
    if not os.path.isfile(file_path):
        abort(404)

    mimetype = "application/octet-stream"
    if lower_name.endswith(".exe"):
        mimetype = "application/vnd.microsoft.portable-executable"
    elif lower_name.endswith(".apk"):
        mimetype = "application/vnd.android.package-archive"
    elif lower_name.endswith(".sha256"):
        mimetype = "text/plain; charset=utf-8"

    return send_file(
        file_path,
        as_attachment=True,
        download_name=safe_name,
        mimetype=mimetype,
    )


@app.route("/<path:filename>", methods=["GET"])
def static_files(filename):
    """Serve static assets (CSS, JS, SVG, self-hosted fonts) for the public download website."""
    if not filename or filename.startswith("api/") or filename.startswith("ws/"):
        abort(404)
    return send_from_directory(SITE_DIR, filename)


# =====================================================================
# WINDOWS COMPANION APP INSTALLER DOWNLOAD
# =====================================================================
@app.route("/download/windows-agent", methods=["GET"])
@app.route("/download/agent", methods=["GET"])
def download_windows_agent():
    """
    Serves the Windows Device Agent installer (.exe) directly from the server,
    or falls back to the latest GitHub Release asset.
    """
    candidates = [
        (os.path.join(DOWNLOADS_DIR, "AIVA-Setup.exe"), "AIVA-Setup.exe"),
        (os.path.join(DOWNLOADS_DIR, "AIVA-Device-Agent-Setup-1.0.0.exe"), "AIVA-Device-Agent-Setup-1.0.0.exe"),
        (os.path.join(BASE_DIR, "windows-agent", "dist", "AIVA Device Agent Setup 1.0.0.exe"), "AIVA-Device-Agent-Setup-1.0.0.exe"),
    ]
    for path, download_name in candidates:
        if os.path.exists(path):
            return send_file(
                path,
                as_attachment=True,
                download_name=download_name,
                mimetype="application/vnd.microsoft.portable-executable"
            )

    # Fallback: Redirect to GitHub Releases download URL
    return redirect("https://github.com/Tej142/Aiva/releases/latest/download/AIVA-Device-Agent-Setup-1.0.0.exe")


# =====================================================================
# REST APIS FOR WEB UI HUD & CONTROLS
# =====================================================================
def _build_chat_response_payload(
    msg: str,
    result: dict,
    *,
    sources: list = None,
    tts_first_audio_ms: float = 0.0,
    path: Optional[str] = None,
) -> dict:
    """Build normalized non-stream / stream final payload with optional screenshot capture."""
    reply_text = result.get("response", "Done.")
    clean_sources = normalize_sources(sources if sources is not None else (result.get("sources") or []))
    tools = list(result.get("tools") or [])
    timings = dict(result.get("timings") or {})
    if tts_first_audio_ms > 0 and "tts_first_audio_ms" not in timings:
        timings["tts_first_audio_ms"] = round(tts_first_audio_ms, 1)

    artifacts = list(result.get("artifacts") or [])
    active_path = str(path or result.get("path") or ("agent_core" if is_agent_core_enabled() else "legacy"))
    payload = {
        "status": "success",
        "query": msg,
        "response": reply_text,
        "speech_text": result.get("speech_text") or _clean_for_speech(reply_text),
        "sources": clean_sources,
        "artifacts": artifacts,
        "route": result.get("route", "general"),
        "tag": result.get("tag") or ("task" if tools else "conversation"),
        "tier": int(result.get("tier", _infer_legacy_tier(result.get("route", "general")))),
        "path": active_path,
        "tools": tools,
        "timings": timings,
        "should_end_session": bool(result.get("should_end_session", False)),
    }

    screenshot_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "storage", "last_screenshot.png")
    if not artifacts and os.path.exists(screenshot_path) and (
        "screen" in msg.lower() or "shot" in msg.lower() or "screenshot" in tools
    ):
        with open(screenshot_path, "rb") as img_file:
            payload["screenshot_base64"] = base64.b64encode(img_file.read()).decode("utf-8")

    return payload


def _maybe_direct_vision(msg: str, user_id: str):
    """Preserve legacy direct screen inspection shortcut when AIVA_AGENT_CORE is off."""
    if is_agent_core_enabled():
        return None
    if not (any(w in msg.lower() for w in ["screen", "screenshot", "what is on my screen", "inspect screen"]) and kernel and hasattr(kernel, "capabilities")):
        return None
    inspect_handler = kernel.capabilities.get("inspect_screen")
    if not inspect_handler:
        return None
    return inspect_handler


@app.route("/api/chat", methods=["POST"])
def api_chat():
    """Processes queries from the Web UI HUD."""
    data = request.json or {}
    msg = data.get("message") or data.get("query") or ""

    if not msg:
        return jsonify({"status": "error", "error": "Missing message"}), 400

    # Strict user identification: require authenticated session
    auth_user = get_authenticated_user()
    if not auth_user:
        return jsonify({"status": "error", "error": "Authentication required. Please log in."}), 401

    if kernel and hasattr(kernel, "set_active_user"):
        kernel.set_active_user(auth_user["id"])
    if kernel and getattr(kernel, "discovery_scheduler", None):
        kernel.discovery_scheduler.note_interactive_activity()

    t0 = time.perf_counter()
    log_agent("http_chat", 0.0, "start", channel="hud")
    try:
        result = None
        used_agent_core = bool(
            kernel and getattr(kernel, "agent_orchestrator", None) and is_agent_core_enabled()
        )
        inspect_handler = _maybe_direct_vision(msg, auth_user["id"])
        if inspect_handler:
            try:
                v_res = run_async(inspect_handler({"query": msg, "user_id": auth_user["id"]}), timeout=15.0)
                if v_res and v_res.get("analysis"):
                    result = {"response": v_res["analysis"], "route": "vision", "tier": 0, "tag": "action"}
            except Exception as v_err:
                log_agent("http_vision", 0.0, "warn", err=type(v_err).__name__)

        if not result:
            result = run_async(
                kernel.input_handler.process_query(
                    msg,
                    speak=False,
                    user_id=auth_user["id"],
                    channel="hud",
                    session_id=str(data.get("session_id") or "default"),
                )
            )

        active_path = "agent_core" if used_agent_core else "legacy"
        response_data = _build_chat_response_payload(msg, result, path=active_path)
        reply_text = response_data["response"]

        # Synthesize neural voice audio (Edge TTS) for client playback
        if reply_text and data.get("include_audio", True):
            t_tts = time.perf_counter()
            audio_b64 = None
            try:
                if kernel and getattr(kernel, "voice_service", None) and hasattr(kernel.voice_service, "generate_tts_audio"):
                    audio_bytes = run_async(kernel.voice_service.generate_tts_audio(_clean_for_speech(reply_text)), timeout=6.0)
                    if audio_bytes:
                        audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")
                elif kernel and getattr(kernel, "voice_service", None):
                    clean_tts = _clean_for_speech(reply_text)
                    if clean_tts:
                        from services.voice_service import _has_telugu_script, VOICE_MOHAN, VOICE_PRABHAT, RATE_PRABHAT, RATE_MOHAN, PITCH_PRABHAT, PITCH_MOHAN
                        tel = _has_telugu_script(clean_tts)
                        audio_bytes = run_async(kernel.voice_service._generate_edge_tts_bytes(
                            clean_tts,
                            VOICE_MOHAN if tel else VOICE_PRABHAT,
                            RATE_MOHAN if tel else RATE_PRABHAT,
                            PITCH_MOHAN if tel else PITCH_PRABHAT,
                        ), timeout=6.0)
                        if audio_bytes:
                            audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")
            except Exception as tts_err:
                log_agent("http_tts", 0.0, "warn", err=type(tts_err).__name__)
            if audio_b64:
                response_data["audio_base64"] = audio_b64
                response_data["timings"]["tts_first_audio_ms"] = round((time.perf_counter() - t_tts) * 1000, 1)

        total_ms = round((time.perf_counter() - t0) * 1000, 1)
        if not used_agent_core:
            _get_telemetry_recorder().record(
                user_id=auth_user["id"],
                tier=response_data["tier"],
                channel="hud",
                tag=response_data["tag"],
                total_ms=total_ms,
                tts_first_audio_ms=float(response_data["timings"].get("tts_first_audio_ms", 0.0)),
                tools=response_data["tools"],
                success=True,
            )

        log_agent("http_chat", total_ms, "ok", tier=response_data["tier"], tag=response_data["tag"], path=active_path)
        return jsonify(response_data)
    except Exception as e:
        log_agent("http_chat", round((time.perf_counter() - t0) * 1000, 1), "error", err=type(e).__name__)
        return jsonify({"status": "error", "error": str(e)}), 500


@app.route("/api/chat/stream", methods=["POST"])
def api_chat_stream():
    """Stream Server-Sent Events (status, tool, delta, audio_chunk, final) for the HUD."""
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or data.get("query") or "").strip()
    if not msg:
        return jsonify({"status": "error", "error": "Missing message"}), 400

    auth_user = get_authenticated_user()
    if not auth_user:
        return jsonify({"status": "error", "error": "Authentication required. Please log in."}), 401

    if kernel and hasattr(kernel, "set_active_user"):
        kernel.set_active_user(auth_user["id"])
    if kernel and getattr(kernel, "discovery_scheduler", None):
        kernel.discovery_scheduler.note_interactive_activity()

    uid = auth_user["id"]
    session_id = str(data.get("session_id") or "default")
    include_audio = bool(data.get("include_audio", True))
    event_q: queue.Queue = queue.Queue()

    async def _produce_stream():
        t0 = time.perf_counter()
        tts_q: asyncio.Queue = asyncio.Queue()
        spoken_buf = ""
        deltas_seen = False
        stream_tts_sentences = 0
        stream_tts_chars = 0
        tts_chunk_idx = 0
        tts_first_audio_ms = 0.0

        async def _tts_worker():
            nonlocal tts_chunk_idx, tts_first_audio_ms
            while True:
                sentence = await tts_q.get()
                if sentence is None:
                    break
                if not include_audio or len(sentence.strip()) < 2:
                    continue
                b64 = await _synthesize_tts_chunk(sentence)
                if b64:
                    if tts_first_audio_ms == 0.0:
                        tts_first_audio_ms = round((time.perf_counter() - t0) * 1000, 1)
                    event_q.put((
                        "audio_chunk",
                        {"index": tts_chunk_idx, "text": sentence, "audio_base64": b64},
                    ))
                    tts_chunk_idx += 1

        tts_task = asyncio.create_task(_tts_worker())
        event_q.put(("status", {"status": "thinking"}))

        async def _on_event(ev: dict):
            nonlocal spoken_buf, deltas_seen, stream_tts_sentences, stream_tts_chars
            if not isinstance(ev, dict):
                return
            ev_type = ev.get("type")
            if ev_type == "status":
                event_q.put(("status", {"status": ev.get("status") or ev.get("stage") or "working"}))
            elif ev_type == "tool":
                event_q.put(("tool", {"name": ev.get("name", ""), "status": ev.get("status", "ok")}))
            elif ev_type == "delta_reset":
                spoken_buf = ""
                deltas_seen = False
                stream_tts_sentences = 0
                stream_tts_chars = 0
                event_q.put(("delta_reset", {}))
            elif ev_type == "delta":
                tok = str(ev.get("delta") or "")
                if not tok:
                    return
                deltas_seen = True
                event_q.put(("delta", {"delta": tok}))
                if include_audio and stream_tts_sentences < 2 and stream_tts_chars < 260:
                    spoken_buf += tok
                    if spoken_buf.lstrip().startswith(("{", "```")):
                        return
                    sentences, spoken_buf = pop_complete_sentences(spoken_buf)
                    for sent in sentences:
                        if stream_tts_sentences >= 2 or stream_tts_chars >= 260:
                            break
                        stream_tts_sentences += 1
                        stream_tts_chars += len(sent)
                        await tts_q.put(sent)

        try:
            used_agent_core = bool(
                kernel and getattr(kernel, "agent_orchestrator", None) and is_agent_core_enabled()
            )
            result = None
            inspect_handler = _maybe_direct_vision(msg, uid)
            if inspect_handler:
                try:
                    event_q.put(("status", {"status": "inspecting screen"}))
                    v_res = await asyncio.wait_for(
                        inspect_handler({"query": msg, "user_id": uid}), timeout=15.0
                    )
                    if v_res and v_res.get("analysis"):
                        result = {"response": v_res["analysis"], "route": "vision", "tier": 0, "tag": "action"}
                except Exception as v_err:
                    log_agent("http_stream_vision", 0.0, "warn", err=type(v_err).__name__)

            if not result:
                if used_agent_core:
                    result = await kernel.agent_orchestrator.handle_turn(
                        msg,
                        user_id=uid,
                        channel="hud",
                        session_id=session_id,
                        on_event=_on_event,
                    )
                else:
                    result = await kernel.input_handler.process_query(
                        msg,
                        speak=False,
                        user_id=uid,
                        channel="hud",
                        session_id=session_id,
                    )
                    legacy_text = str(result.get("response") or "")
                    if legacy_text:
                        event_q.put(("delta", {"delta": legacy_text}))

            raw_reply = str(result.get("response") or "Done.")
            raw_sources = normalize_sources(result.get("sources") or [])
            if result.get("speech_text"):
                shaped_text = raw_reply
                speech_text = str(result.get("speech_text"))
            else:
                shaped = shape_response(raw_reply, channel="hud", sources=raw_sources)
                shaped_text = shaped["text"]
                speech_text = shaped["speech_text"]
                result = {**result, "response": shaped_text, "speech_text": speech_text}

            if include_audio:
                if deltas_seen and spoken_buf.strip() and stream_tts_sentences < 2 and stream_tts_chars < 260:
                    if not spoken_buf.lstrip().startswith(("{", "```")):
                        await tts_q.put(spoken_buf.strip())
                    spoken_buf = ""
                elif not deltas_seen and speech_text:
                    for sent in split_sentences(speech_text):
                        await tts_q.put(sent)

            await tts_q.put(None)
            await tts_task

            total_ms = round((time.perf_counter() - t0) * 1000, 1)
            active_path = "agent_core" if used_agent_core else "legacy"
            payload = _build_chat_response_payload(
                msg,
                result,
                sources=raw_sources,
                tts_first_audio_ms=tts_first_audio_ms,
                path=active_path,
            )
            payload["path"] = active_path
            if "total_ms" not in payload["timings"]:
                payload["timings"]["total_ms"] = total_ms

            if not used_agent_core:
                _get_telemetry_recorder().record(
                    user_id=uid,
                    tier=payload["tier"],
                    channel="hud",
                    tag=payload["tag"],
                    total_ms=total_ms,
                    tts_first_audio_ms=tts_first_audio_ms,
                    tools=payload["tools"],
                    success=True,
                )

            log_agent(
                "http_chat_stream",
                total_ms,
                "ok",
                tier=payload["tier"],
                tag=payload["tag"],
                path=active_path,
                tts_chunks=tts_chunk_idx,
            )
            event_q.put(("final", payload))
        except Exception as err:
            try:
                await tts_q.put(None)
                await tts_task
            except Exception:
                pass
            total_ms = round((time.perf_counter() - t0) * 1000, 1)
            log_agent("http_chat_stream", total_ms, "error", err=type(err).__name__)
            event_q.put(("error", {"status": "error", "error": str(err)}))
        finally:
            event_q.put(None)

    if kernel_loop and kernel_loop.is_running():
        asyncio.run_coroutine_threadsafe(_produce_stream(), kernel_loop)
    else:
        threading.Thread(target=lambda: asyncio.run(_produce_stream()), daemon=True).start()

    def _sse_generator():
        while True:
            item = event_q.get()
            if item is None:
                break
            ev_name, ev_payload = item
            yield f"event: {ev_name}\ndata: {json.dumps(ev_payload)}\n\n"

    return Response(
        stream_with_context(_sse_generator()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.route("/api/telemetry", methods=["GET"])
@require_auth
def api_telemetry(user):
    """Return strictly per-user non-PII latency, tier distribution, and success rate aggregates."""
    try:
        raw_hours = request.args.get("hours", "24")
        window_hours = max(1.0, min(720.0, float(raw_hours)))
    except Exception:
        window_hours = 24.0
    summary = _get_telemetry_recorder().get_summary(user_id=user["id"], window_hours=window_hours)
    return jsonify({"status": "success", "data": summary})


# =====================================================================
# AGENT FEEDBACK REST APIS (Phase 6: Thumbs up / down per-user feedback)
# =====================================================================
@app.route("/api/feedback", methods=["POST"])
@app.route("/api/agent/feedback", methods=["POST"])
@require_auth
def api_save_feedback(user):
    """Store thumbs-down (or thumbs-up) exchange strictly for the authenticated user_id."""
    data = request.get_json(silent=True) or {}
    user_msg = str(data.get("user_message") or data.get("query") or "").strip()
    assistant_reply = str(data.get("assistant_reply") or data.get("response") or "").strip()
    tier = int(data.get("tier", 1))
    tag = str(data.get("tag", "conversation"))
    tools = data.get("tools") or []
    note = str(data.get("note") or "").strip()
    rating = str(data.get("rating", "thumbs_down")).lower().strip()

    if rating not in ("thumbs_up", "thumbs_down"):
        rating = "thumbs_down"

    # Requirement 2: Thumbs-down stores ONLY that exchange in SQLite table agent_feedback.
    # Mask phone numbers before storing. Never store secrets (reuse core/memory/safety.py filters).
    if rating == "thumbs_down":
        from core.agent.feedback_safety import sanitize_feedback_text
        safe_user_msg = sanitize_feedback_text(user_msg)
        safe_assistant_reply = sanitize_feedback_text(assistant_reply)
        safe_note = sanitize_feedback_text(note)

        feedback_id = db.save_agent_feedback(
            user_id=user["id"],
            user_message=safe_user_msg,
            assistant_reply=safe_assistant_reply,
            tier=tier,
            tag=tag,
            tools=tools,
            note=safe_note,
            rating=rating,
        )
        return jsonify({"status": "success", "id": feedback_id, "rating": rating, "message": "Feedback saved."})
    else:
        # Thumbs-up acknowledges without polluting the failure review store
        return jsonify({"status": "success", "rating": "thumbs_up", "message": "Feedback acknowledged."})


@app.route("/api/agent/feedback", methods=["GET"])
@require_auth
def api_list_feedback(user):
    """List agent feedback items strictly for the authenticated user_id."""
    try:
        limit = max(1, min(500, int(request.args.get("limit", 100))))
        offset = max(0, int(request.args.get("offset", 0)))
    except Exception:
        limit, offset = 100, 0
    items = db.get_agent_feedback(user["id"], limit=limit, offset=offset)
    return jsonify({"status": "success", "items": items})


@app.route("/api/agent/feedback/<int:feedback_id>", methods=["DELETE"])
@require_auth
def api_delete_feedback_item(user, feedback_id):
    """Delete a single feedback item strictly if owned by the authenticated user."""
    ok = db.delete_agent_feedback_item(user["id"], feedback_id)
    if not ok:
        return jsonify({"status": "error", "error": "Feedback item not found"}), 404
    return jsonify({"status": "success", "deleted": True, "id": feedback_id})


@app.route("/api/agent/feedback", methods=["DELETE"])
@require_auth
def api_clear_feedback(user):
    """Delete all feedback items strictly for the authenticated user."""
    deleted_count = db.delete_all_agent_feedback(user["id"])
    return jsonify({"status": "success", "deleted_count": deleted_count})



@app.route("/api/status", methods=["GET"])
def api_status():
    """System health, key pool count, kernel status, and optional per-user telemetry."""
    online_count = len(device_channel._connections) if device_channel else 0
    from core.agent.llm_gateway import LLMGateway
    core_enabled = is_agent_core_enabled()
    t1_models = LLMGateway.get_tier1_models()
    t2_models = LLMGateway.get_tier2_models()
    payload = {
        "status": "online",
        "kernel_running": kernel is not None and kernel.running,
        "devices_online": online_count,
        "key_count": 17,
        "pools": {
            "groq": 7,
            "gemini": 5,
            "mistral": 5
        },
        "agent_core": core_enabled,
        "agent_core_enabled": core_enabled,
        "tier1_models": t1_models,
        "tier2_models": t2_models,
        "active_tier_models": {
            "tier1": t1_models,
            "tier2": t2_models,
        },
        "voice_engine": "Microsoft Edge Neural (en-IN-PrabhatNeural)",
    }
    auth_user = get_authenticated_user()
    if auth_user:
        payload["telemetry"] = _get_telemetry_recorder().get_summary(
            user_id=auth_user["id"],
            window_hours=24.0,
        )
    return jsonify(payload)


# =====================================================================
# AUTHENTICATION REST APIS (Brevo Transactional Email OTP)
# =====================================================================
@app.route("/api/auth/register", methods=["POST"])
def auth_register():
    data = request.get_json(silent=True) or {}
    email = data.get("email", "").strip()
    name = data.get("name", "").strip()
    if not email:
        return jsonify({"status": "error", "message": "Email address is required."}), 400

    ip = request.headers.get("X-Forwarded-For", request.remote_addr)
    success, msg = auth_service.request_otp(email, ip_address=ip, name=name)
    if not success:
        return jsonify({"status": "error", "message": msg}), 400

    return jsonify({"status": "success", "message": msg})


@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json(silent=True) or {}
    email = data.get("email", "").strip()
    if not email:
        return jsonify({"status": "error", "message": "Email address is required."}), 400

    ip = request.headers.get("X-Forwarded-For", request.remote_addr)
    success, msg = auth_service.request_otp(email, ip_address=ip)
    if not success:
        return jsonify({"status": "error", "message": msg}), 400

    return jsonify({"status": "success", "message": msg})


@app.route("/api/auth/verify-otp", methods=["POST"])
def auth_verify_otp():
    data = request.get_json(silent=True) or {}
    email = data.get("email", "").strip()
    otp = str(data.get("otp", "")).strip()
    name = data.get("name", "").strip()

    if not email or not otp:
        return jsonify({"status": "error", "message": "Email and 6-digit OTP code are required."}), 400

    success, msg, result = auth_service.verify_otp(email, otp, name=name)
    if not success:
        return jsonify({"status": "error", "message": msg}), 400

    response = make_response(jsonify({
        "status": "success",
        "message": msg,
        "user": result["user"],
        "tokens": result["tokens"]
    }))

    # Set cookies for shared browser/Electron session
    response.set_cookie(
        "aiva_access_token",
        result["tokens"]["access_token"],
        max_age=result["tokens"]["expires_in"],
        httponly=False,
        samesite="Lax"
    )
    response.set_cookie(
        "aiva_refresh_token",
        result["tokens"]["refresh_token"],
        max_age=30 * 86400,
        httponly=True,
        samesite="Lax"
    )
    return response


@app.route("/api/auth/onboarding", methods=["POST"])
@require_auth
def auth_onboarding(user):
    data = request.get_json(silent=True) or {}
    name = data.get("name", "").strip()
    db.update_user(user["id"], name=name or None, onboarded=1)
    return jsonify({"status": "success", "message": "Onboarding completed successfully."})


@app.route("/api/auth/refresh", methods=["POST"])
def auth_refresh():
    data = request.get_json(silent=True) or {}
    refresh_token = data.get("refresh_token") or request.cookies.get("aiva_refresh_token")

    if not refresh_token:
        return jsonify({"status": "error", "message": "Refresh token is required."}), 400

    success, msg, tokens = auth_service.refresh_access_token(refresh_token)
    if not success:
        return jsonify({"status": "error", "message": msg}), 401

    response = make_response(jsonify({
        "status": "success",
        "message": msg,
        "tokens": tokens
    }))
    response.set_cookie(
        "aiva_access_token",
        tokens["access_token"],
        max_age=tokens["expires_in"],
        httponly=False,
        samesite="Lax"
    )
    response.set_cookie(
        "aiva_refresh_token",
        tokens["refresh_token"],
        max_age=30 * 86400,
        httponly=True,
        samesite="Lax"
    )
    return response


@app.route("/api/auth/logout", methods=["POST"])
def auth_logout():
    data = request.get_json(silent=True) or {}
    refresh_token = data.get("refresh_token") or request.cookies.get("aiva_refresh_token")
    if refresh_token:
        auth_service.revoke_refresh_token(refresh_token)

    response = make_response(jsonify({"status": "success", "message": "Logged out successfully."}))
    response.delete_cookie("aiva_access_token")
    response.delete_cookie("aiva_refresh_token")
    return response


@app.route("/api/auth/me", methods=["GET"])
@require_auth
def auth_me(user):
    devices = device_manager.list_devices(user["id"])
    with device_channel._channel_lock:
        online_ids = set(device_channel._connections.keys())

    for dev in devices:
        dev["is_online"] = dev["id"] in online_ids

    fresh_user = db.get_user_by_id(user["id"]) or user
    link = db.get_verified_link_for_user(fresh_user["id"]) if hasattr(db, "get_verified_link_for_user") else None
    gate_state = fresh_user.get("gate_state", "active")
    return jsonify({
        "status": "success",
        "user": {
            "id": fresh_user["id"],
            "email": fresh_user["email"],
            "name": fresh_user.get("name", ""),
            "onboarded": fresh_user.get("onboarded", 0),
            "gate_state": gate_state,
            "auth_source": fresh_user.get("auth_source", "email_otp"),
            "is_admin": is_admin_user(fresh_user),
            "whatsapp_linked": bool(link),
            "verified_phone_masked": mask_phone(link["phone_e164"]) if link else "",
            "created_at": fresh_user["created_at"],
        },
        "devices": devices
    })


# =====================================================================
# DEVICE REGISTRY REST APIS
# =====================================================================
@app.route("/api/devices", methods=["GET"])
@require_auth
def get_devices(user):
    devices = device_manager.list_devices(user["id"])
    with device_channel._channel_lock:
        online_ids = set(device_channel._connections.keys())

    for dev in devices:
        dev["is_online"] = dev["id"] in online_ids

    return jsonify({"status": "success", "devices": devices})


@app.route("/api/devices/register", methods=["POST"])
@require_auth
def register_device(user):
    data = request.get_json(silent=True) or {}
    name = data.get("name") or "Windows PC"
    platform_str = data.get("platform") or "windows"
    app_version = data.get("app_version") or "1.0.0"
    capabilities = data.get("capabilities", data.get("tools"))
    state = data.get("state") if isinstance(data.get("state"), dict) else {}

    existing = device_manager.list_devices(user["id"])
    approved_existing = [d for d in existing if d.get("approved", True)]
    otp_at = user.get("_otp_at")
    otp_window = float(os.getenv("AIVA_OTP_APPROVAL_WINDOW_S", "900"))
    recent_otp = bool(otp_at and (time.time() - float(otp_at)) <= otp_window)
    require_approval_flag = os.getenv("AIVA_REQUIRE_NEW_DEVICE_APPROVAL", "true").strip().lower() not in ("0", "false", "no")
    explicit_require = bool(data.get("require_approval", False))

    should_require_approval = bool(
        approved_existing and (explicit_require or (require_approval_flag and not recent_otp))
    )

    success, msg, result = device_manager.register_device(
        user_id=user["id"],
        name=name,
        platform=platform_str,
        app_version=app_version,
        capabilities=capabilities,
        state=state,
        approved=not should_require_approval,
    )
    if not success:
        return jsonify({"status": "error", "message": msg}), 400

    device = result["device"]
    device_tokens = None
    if device.get("approved", True):
        device_tokens = auth_service.generate_tokens(
            user["id"],
            user["email"],
            token_version=int(user.get("token_version", 1) or 1),
            device_id=device["id"],
            otp_verified_at=int(otp_at) if otp_at else None,
        )
    else:
        _deliver_to_hud(user["id"], {
            "type": "device_approval_requested",
            "device": device,
            "approval": result.get("approval"),
        })

    return jsonify({
        "status": "success",
        "message": msg,
        "device": device,
        "device_token": result["device_token"],
        "tokens": device_tokens,
        "requires_approval": result.get("requires_approval", False),
        "approval": result.get("approval"),
    }), 201


@app.route("/api/devices/<device_id>", methods=["PATCH"])
@require_auth
def rename_device(user, device_id):
    data = request.json or {}
    new_name = data.get("name", "").strip()
    if not new_name:
        return jsonify({"status": "error", "message": "Device name is required."}), 400

    success, msg = device_manager.rename_device(device_id=device_id, user_id=user["id"], new_name=new_name)
    if not success:
        return jsonify({"status": "error", "message": msg}), 404

    return jsonify({"status": "success", "message": msg})


@app.route("/api/devices/<device_id>", methods=["DELETE"])
@require_auth
def revoke_device(user, device_id):
    device_channel.disconnect_device(device_id, reason="revoked")
    success, msg = device_manager.revoke_device(device_id=device_id, user_id=user["id"])
    if not success:
        return jsonify({"status": "error", "message": msg}), 404

    return jsonify({"status": "success", "message": msg})


@app.route("/api/devices/approvals", methods=["GET"])
@require_auth
def list_device_approvals(user):
    pending = db.list_pending_device_approvals(user["id"])
    return jsonify({"status": "success", "approvals": pending})


@app.route("/api/devices/<device_id>/approve", methods=["POST"])
@require_auth
def approve_device_endpoint(user, device_id):
    caller_dev_id = user.get("_auth_device_id") or ""
    if caller_dev_id and caller_dev_id == device_id:
        return jsonify({"status": "error", "message": "A pending device cannot approve itself."}), 403
    # Require either an already-approved bound device OR a fresh email-OTP session
    if caller_dev_id:
        caller_dev = device_manager.get_device(caller_dev_id, user_id=user["id"])
        if not caller_dev or not caller_dev.get("approved", True):
            return jsonify({"status": "error", "message": "Only an approved device can approve another device."}), 403
    else:
        otp_at = user.get("_otp_at")
        otp_window = float(os.getenv("AIVA_OTP_APPROVAL_WINDOW_S", "900"))
        if not (otp_at and (time.time() - float(otp_at)) <= otp_window):
            return jsonify({"status": "error", "message": "Approve from an existing logged-in device or via email OTP."}), 403

    ok, msg = device_manager.approve_device(user["id"], device_id, approved_by_device_id=caller_dev_id or "email_otp")
    if not ok:
        return jsonify({"status": "error", "message": msg}), 404
    _deliver_to_hud(user["id"], {"type": "device_approved", "device_id": device_id})
    return jsonify({"status": "success", "message": msg, "device_id": device_id})


@app.route("/api/devices/<device_id>/deny", methods=["POST"])
@require_auth
def deny_device_endpoint(user, device_id):
    caller_dev_id = user.get("_auth_device_id") or ""
    ok, msg = device_manager.deny_device(user["id"], device_id, denied_by_device_id=caller_dev_id)
    if not ok:
        return jsonify({"status": "error", "message": msg}), 404
    device_channel.disconnect_device(device_id, reason="denied")
    return jsonify({"status": "success", "message": msg})


@app.route("/api/devices/<device_id>/request-approval-otp", methods=["POST"])
@require_auth
def request_device_approval_otp(user, device_id):
    recent_cnt = db.count_recent_otps_by_email(user["email"], window_seconds=600.0)
    if recent_cnt >= 5:
        return jsonify({"status": "error", "message": "Too many OTP requests. Please wait 10 minutes."}), 429
    ok, msg, _ = auth_service.send_device_approval_otp(user["id"], user["email"], device_id)
    if not ok:
        return jsonify({"status": "error", "message": msg}), 404
    return jsonify({"status": "success", "message": msg})


@app.route("/api/devices/<device_id>/approve-otp", methods=["POST"])
@require_auth
def approve_device_with_otp(user, device_id):
    data = request.get_json(silent=True) or {}
    otp = str(data.get("otp") or "").strip()
    if len(otp) != 6 or not otp.isdigit():
        return jsonify({"status": "error", "message": "Valid 6-digit OTP is required."}), 400
    approval = db.get_latest_device_approval(user["id"], device_id)
    if not approval or not approval.get("otp_hash"):
        return jsonify({"status": "error", "message": "No active approval OTP found for this device."}), 404
    expected_hash = auth_service.hash_otp(otp, approval["otp_salt"])
    import hmac as _hmac
    if not _hmac.compare_digest(expected_hash, approval["otp_hash"]):
        return jsonify({"status": "error", "message": "Invalid approval OTP."}), 400
    ok, msg = device_manager.approve_device(user["id"], device_id, approved_by_device_id="email_otp")
    if not ok:
        return jsonify({"status": "error", "message": msg}), 404
    dev_tokens = auth_service.generate_tokens(
        user["id"],
        user["email"],
        token_version=int(user.get("token_version", 1) or 1),
        device_id=device_id,
        otp_verified_at=int(time.time()),
    )
    return jsonify({"status": "success", "message": msg, "tokens": dev_tokens})


@app.route("/api/devices/<device_id>/execute", methods=["POST"])
@require_auth
def execute_device_tool_direct(user, device_id):
    """Direct quick-action tool execution without invoking LLM."""
    data = request.get_json(silent=True) or {}
    tool = str(data.get("tool") or data.get("action") or "").strip()
    if not tool:
        return jsonify({"status": "error", "error_code": "MISSING_TOOL", "message": "Tool name is required."}), 400
    params = data.get("params") if isinstance(data.get("params"), dict) else {}
    confirmed = bool(data.get("confirmed", False))
    from_device = str(data.get("from_device") or user.get("_auth_device_id") or "cloud")
    timeout = data.get("timeout")

    reply = run_async(
        device_channel.route_envelope(
            user_id=user["id"],
            tool=tool,
            params=params,
            from_device=from_device,
            to_device=device_id,
            confirmed=confirmed,
            timeout=float(timeout) if timeout is not None else None,
        ),
        timeout=35.0,
    )
    http_code = 200
    if reply.get("error_code") == "CROSS_USER_DENIED":
        http_code = 403
    elif reply.get("error_code") == "RATE_LIMITED":
        http_code = 429
    return jsonify(reply), http_code


@app.route("/api/devices/route", methods=["POST"])
@require_auth
def route_device_command(user):
    """Device-agnostic envelope routing endpoint: any device -> any user-owned device."""
    data = request.get_json(silent=True) or {}
    tool = str(data.get("tool") or "").strip()
    to_device = str(data.get("to_device") or "").strip() or None
    if not tool:
        return jsonify({"status": "error", "error_code": "MISSING_TOOL", "message": "Tool name is required."}), 400
    params = data.get("params") if isinstance(data.get("params"), dict) else {}
    confirmed = bool(data.get("confirmed", False))
    from_device = str(data.get("from_device") or user.get("_auth_device_id") or "cloud")
    timeout = data.get("timeout")

    reply = run_async(
        device_channel.route_envelope(
            user_id=user["id"],
            tool=tool,
            params=params,
            from_device=from_device,
            to_device=to_device,
            target_device_name=data.get("device_name"),
            cmd_id=data.get("id"),
            nonce=data.get("nonce"),
            confirmed=confirmed,
            timeout=float(timeout) if timeout is not None else None,
        ),
        timeout=35.0,
    )
    http_code = 200
    if reply.get("error_code") == "CROSS_USER_DENIED":
        http_code = 403
    elif reply.get("error_code") == "RATE_LIMITED":
        http_code = 429
    return jsonify(reply), http_code


@app.route("/api/tools", methods=["GET"])
@require_auth
def list_live_tools(user):
    """Return cloud-side tools plus live advertised tools per online device for this user."""
    cloud_tools = []
    if kernel and getattr(kernel, "tool_registry", None):
        for spec in kernel.tool_registry.list_specs():
            cloud_tools.append({
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.parameters,
                "danger_level": spec.risk,
                "category": spec.category,
            })
    online_devices = device_channel.get_online_devices_for_user(user["id"])
    device_tools = [
        {
            "device_id": d["id"],
            "device_name": d["name"],
            "platform": d["platform"],
            "state": d.get("state") or {},
            "tools": device_channel.get_device_tools(d["id"]),
        }
        for d in online_devices
    ]
    return jsonify({
        "status": "success",
        "cloud_tools": cloud_tools,
        "device_tools": device_tools,
    })


# =====================================================================
# ARTIFACT SIGNED UPLOAD / DOWNLOAD APIS (24h auto-purge)
# =====================================================================
@app.route("/api/artifacts/upload-url", methods=["POST"])
@require_auth
def create_artifact_upload_url(user):
    artifact_service.purge_expired_artifacts()
    data = request.get_json(silent=True) or {}
    filename = str(data.get("filename") or "artifact.jpg")
    mime_type = str(data.get("mime_type") or "image/jpeg")
    device_id = str(data.get("device_id") or user.get("_auth_device_id") or "")
    try:
        ticket = artifact_service.create_signed_upload_ticket(
            user_id=user["id"],
            device_id=device_id,
            filename=filename,
            mime_type=mime_type,
        )
    except ValueError as verr:
        return jsonify({"status": "error", "message": str(verr)}), 400
    return jsonify({"status": "success", **ticket})


@app.route("/api/artifacts/<artifact_id>/upload", methods=["PUT", "POST"])
def upload_artifact_signed(artifact_id):
    uid = request.args.get("uid", "")
    did = request.args.get("did", "")
    exp_raw = request.args.get("exp", "0")
    mime = request.args.get("mime", "application/octet-stream")
    name = request.args.get("name", "artifact.bin")
    sig = request.args.get("sig", "")
    try:
        exp = int(exp_raw)
    except ValueError:
        return jsonify({"status": "error", "message": "Invalid expiry."}), 400

    if not artifact_service.verify_upload_ticket(
        artifact_id=artifact_id,
        user_id=uid,
        device_id=did,
        exp=exp,
        mime_type=mime,
        sig=sig,
    ):
        return jsonify({"status": "error", "message": "Invalid or expired upload signature."}), 403

    owner = db.get_user_by_id(uid)
    if not owner or not owner.get("is_active", 1) or owner.get("gate_state", "active") != "active":
        return jsonify({"status": "error", "message": "Account is not active."}), 403

    raw_bytes = request.get_data()
    try:
        rec = artifact_service.store_artifact_bytes(
            artifact_id=artifact_id,
            user_id=uid,
            device_id=did,
            filename=name,
            mime_type=mime,
            data=raw_bytes,
        )
    except ValueError as verr:
        return jsonify({"status": "error", "message": str(verr)}), 400

    return jsonify({
        "status": "success",
        "artifact": {
            "id": rec["id"],
            "filename": rec["filename"],
            "mime_type": rec["mime_type"],
            "size_bytes": rec["size_bytes"],
            "sha256": rec["sha256"],
            "url": rec["url"],
            "signed_url": rec["signed_url"],
            "expires_at": rec["expires_at"],
        },
    }), 201


@app.route("/api/artifacts/<artifact_id>", methods=["GET"])
def download_artifact(artifact_id):
    auth_user = get_authenticated_user()
    target_uid = None
    if auth_user:
        target_uid = auth_user["id"]
    else:
        uid = request.args.get("uid", "")
        exp_raw = request.args.get("exp", "0")
        sig = request.args.get("sig", "")
        try:
            exp = int(exp_raw)
        except ValueError:
            return jsonify({"status": "error", "message": "Authentication required."}), 401
        if not artifact_service.verify_download_signature(artifact_id, uid, exp, sig):
            return jsonify({"status": "error", "message": "Invalid or expired signature."}), 403
        target_uid = uid

    rec = artifact_service.get_artifact_for_user(artifact_id, target_uid)
    if not rec:
        return jsonify({"status": "error", "message": "Artifact not found or expired."}), 404
    return send_file(rec["file_path"], mimetype=rec["mime_type"], download_name=rec["filename"])


@app.route("/api/devices/audit-logs", methods=["GET"])
@require_auth
def get_audit_logs(user):
    limit = request.args.get("limit", 50, type=int)
    logs = db.get_recent_audit_logs(user["id"], limit=limit)
    return jsonify({"status": "success", "audit_logs": logs})


# =====================================================================
# REAL-TIME SECURE WEBSOCKET ENDPOINTS (/ws/device & /ws/hud)
# =====================================================================
@sock.route("/ws/device")
def ws_device_endpoint(ws):
    device_channel.handle_ws_connection(ws, request.environ)


@sock.route("/ws/hud")
def ws_hud_endpoint(ws):
    """Authenticated WebSocket channel for HUD notifications, proactive reminders & briefings."""
    token = request.args.get("token") or request.cookies.get("aiva_access_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
    payload = auth_service.verify_access_token(token) if token else None
    if not payload:
        try:
            ws.send(json.dumps({"type": "error", "error": "unauthorized"}))
        except Exception:
            pass
        return
    uid = payload.get("sub") or payload.get("user_id")
    if not uid:
        return
    hud_user = db.get_user_by_id(uid)
    if not hud_user or not hud_user.get("is_active", 1) or hud_user.get("gate_state", "active") in ("blocked", "revoked"):
        try:
            ws.send(json.dumps({"type": "error", "error": "unauthorized"}))
        except Exception:
            pass
        return
    with _hud_ws_lock:
        _hud_ws_clients.setdefault(uid, set()).add(ws)
    try:
        gate_state = hud_user.get("gate_state", "active")
        ws.send(json.dumps({"type": "connected", "channel": "hud", "gate_state": gate_state}))
        # Flush recent undelivered notifications only for active verified accounts
        if gate_state == "active":
            mem = _get_memory_engine()
            recent = mem.scheduler.recent_notifications.get(uid, [])[-5:]
            for item in recent:
                ws.send(json.dumps({"type": "memory_notification", **item}))
        while True:
            msg = ws.receive(timeout=30)
            if msg is None:
                # Poll timeout or closed; verify connection on next cycle
                continue
    except Exception:
        pass
    finally:
        with _hud_ws_lock:
            _hud_ws_clients.get(uid, set()).discard(ws)


# =====================================================================
# UNIFIED MEMORY & REMINDER APIS (JWT-protected, user_id-scoped)
# =====================================================================
@app.route("/api/memory", methods=["GET"])
@require_auth
def api_memory(user):
    """Fetch memories (searchable, filterable by type), entities, reminders, settings, and task patterns."""
    uid = user["id"]
    engine = _get_memory_engine()
    mem_type = request.args.get("type") or None
    search_q = (request.args.get("q") or request.args.get("search") or "").strip() or None

    items = engine.list_memories(uid, mem_type=mem_type, search=search_q, limit=250)
    grouped = {}
    for m in items:
        grouped.setdefault(m["type"], []).append(m)

    entities = engine.list_entities(uid)
    reminders = engine.list_reminders(uid)
    settings = engine.get_settings(uid)
    task_patterns = db.get_user_task_patterns(uid)
    return jsonify({
        "status": "success",
        "memories": items,
        "grouped": grouped,
        "entities": entities,
        "reminders": reminders,
        "settings": settings,
        "preferred_name": engine.get_preferred_name(uid),
        "display_name": engine.get_user_display_name(uid),
        "task_patterns": task_patterns,
    })


@app.route("/api/memory/<memory_id>", methods=["PATCH", "DELETE"])
@require_auth
def api_memory_item(user, memory_id):
    """Edit or permanently forget a single memory belonging to the authenticated user."""
    uid = user["id"]
    engine = _get_memory_engine()
    if request.method == "DELETE":
        ok = engine.forget_memory(uid, memory_id)
        if not ok:
            return jsonify({"status": "error", "error": "Memory not found"}), 404
        return jsonify({"status": "success", "deleted": memory_id})

    body = request.get_json(silent=True) or {}
    try:
        updated = engine.update_memory(
            uid,
            memory_id,
            content=body.get("content"),
            summary=body.get("summary"),
            importance=body.get("importance"),
            mem_type=body.get("type"),
            entities=body.get("entities"),
        )
    except ValueError as err:
        return jsonify({"status": "error", "error": str(err)}), 400
    if not updated:
        return jsonify({"status": "error", "error": "Memory not found"}), 404
    return jsonify({"status": "success", "memory": updated})


@app.route("/api/memory/forget-all", methods=["POST"])
@require_auth
def api_memory_forget_all(user):
    """Erase all memories, entities, links, FTS entries, embeddings, and reminders for one user."""
    uid = user["id"]
    body = request.get_json(silent=True) or {}
    if body.get("confirm") is not True:
        return jsonify({
            "status": "error",
            "error": "confirmation_required",
            "message": "Pass {\"confirm\": true} to permanently erase all your memory data.",
        }), 400
    deleted = _get_memory_engine().forget_all(uid)
    return jsonify({"status": "success", "deleted": deleted})


@app.route("/api/memory/export", methods=["GET"])
@require_auth
def api_memory_export(user):
    """Download complete user memory export as JSON."""
    uid = user["id"]
    export_payload = _get_memory_engine().export_user_data(uid)
    resp = make_response(json.dumps(export_payload, indent=2))
    resp.headers["Content-Type"] = "application/json"
    resp.headers["Content-Disposition"] = 'attachment; filename="aiva-memory-export.json"'
    return resp


@app.route("/api/memory/settings", methods=["GET", "PATCH"])
@require_auth
def api_memory_settings(user):
    """Read or update per-user memory controls (memory_enabled, learning_paused, quiet_hours, morning_briefing)."""
    uid = user["id"]
    engine = _get_memory_engine()
    if request.method == "PATCH":
        patch = request.get_json(silent=True) or {}
        settings = engine.update_settings(uid, patch)
        return jsonify({"status": "success", "settings": settings})
    return jsonify({"status": "success", "settings": engine.get_settings(uid)})


# =====================================================================
# DISCOVERY MODE APIS (JWT-protected, strictly user_id-scoped)
# =====================================================================
@app.route("/discovery/toggle", methods=["POST"])
@app.route("/api/discovery/toggle", methods=["POST"])
@require_auth
def discovery_toggle(user):
    """Toggle Discovery Mode on/off for the authenticated user and stop any active worker when off."""
    uid = user["id"]
    body = request.get_json(silent=True) or {}
    enabled = body.get("enabled") if "enabled" in body else None
    if enabled is not None and not isinstance(enabled, bool):
        if isinstance(enabled, str):
            enabled = enabled.strip().lower() in ("1", "true", "yes", "on")
        else:
            enabled = bool(enabled)
    budgets = body.get("budgets") if isinstance(body.get("budgets"), dict) else None
    store = _get_discovery_store()
    updated = store.set_enabled(uid, enabled=enabled, budgets=budgets)
    sched = getattr(kernel, "discovery_scheduler", None) if kernel else None
    if not updated["enabled"] and sched is not None:
        try:
            sched.stop_user_run(uid)
        except Exception:
            pass
    elif updated["enabled"] and sched is not None:
        try:
            sched.notify_user_enabled(uid)
        except Exception:
            pass
    summary = store.get_status_summary(uid)
    return jsonify({
        "status": "success",
        "enabled": updated["enabled"],
        "updated_at": updated["updated_at"],
        **summary,
    })


@app.route("/discovery/status", methods=["GET"])
@app.route("/api/discovery/status", methods=["GET"])
@require_auth
def discovery_status(user):
    """Return Discovery Mode status, today's counts, quota meters, and circuit-breaker state."""
    uid = user["id"]
    store = _get_discovery_store()
    summary = store.get_status_summary(uid)
    sched = getattr(kernel, "discovery_scheduler", None) if kernel else None
    runtime_state = sched.get_user_runtime_state(uid) if sched is not None else {
        "worker_running": False,
        "circuit_open": False,
        "circuit_open_until": None,
        "consecutive_failures": 0,
    }
    return jsonify({"status": "success", **summary, **runtime_state})


@app.route("/discovery/run-now", methods=["POST"])
@app.route("/api/discovery/run-now", methods=["POST"])
@require_auth
def discovery_run_now(user):
    """Trigger an immediate Discovery research pass for the authenticated user."""
    uid = user["id"]
    body = request.get_json(silent=True) or {}
    topic = (body.get("topic") or "").strip() or None
    sched = getattr(kernel, "discovery_scheduler", None) if kernel else None
    if sched is None:
        return jsonify({
            "status": "error",
            "error": "worker_unavailable",
            "message": "Discovery background worker is not active.",
        }), 503

    try:
        res = run_async(sched.trigger_manual_run(uid, topic=topic), timeout=45.0)
        return jsonify({"status": "success", "run": res})
    except ValueError as err:
        return jsonify({"status": "error", "error": "invalid_request", "message": str(err)}), 400
    except Exception as err:
        return jsonify({"status": "error", "error": "run_failed", "message": str(err)}), 500


@app.route("/discovery/items", methods=["GET"])
@app.route("/api/discovery/items", methods=["GET"])
@require_auth
def discovery_list_items(user):
    """List Discovery knowledge items for the authenticated user filtered by status/kind/query."""
    uid = user["id"]
    status_filter = (request.args.get("status") or "").strip() or None
    kind_filter = (request.args.get("kind") or "").strip() or None
    search_q = (request.args.get("q") or request.args.get("search") or "").strip() or None
    try:
        limit = max(1, min(500, int(request.args.get("limit", 100))))
    except (TypeError, ValueError):
        limit = 100

    store = _get_discovery_store()
    items = store.list_items(uid, status=status_filter, kind=kind_filter, query=search_q, limit=limit)
    return jsonify({"status": "success", "items": items, "count": len(items)})


@app.route("/discovery/items/<item_id>", methods=["PATCH", "DELETE"])
@app.route("/api/discovery/items/<item_id>", methods=["PATCH", "DELETE"])
@require_auth
def discovery_item_detail(user, item_id):
    """Approve, reject, pin/unpin, or delete one Discovery knowledge item owned by user."""
    uid = user["id"]
    store = _get_discovery_store()
    if request.method == "DELETE":
        ok = store.delete_item(uid, item_id)
        if not ok:
            return jsonify({"status": "error", "error": "not_found", "message": "Knowledge item not found."}), 404
        return jsonify({"status": "success", "deleted": item_id})

    body = request.get_json(silent=True) or {}
    action = body.get("action")
    status = body.get("status")
    pinned = body.get("pinned")
    try:
        updated = store.patch_item(uid, item_id, action=action, status=status, pinned=pinned)
    except ValueError as err:
        return jsonify({"status": "error", "error": "invalid_patch", "message": str(err)}), 400
    if not updated:
        return jsonify({"status": "error", "error": "not_found", "message": "Knowledge item not found."}), 404
    return jsonify({"status": "success", "item": updated})


@app.route("/discovery/topics", methods=["GET", "POST", "DELETE"])
@app.route("/api/discovery/topics", methods=["GET", "POST", "DELETE"])
@require_auth
def discovery_topics(user):
    """List, create, or delete per-user Discovery research topics."""
    uid = user["id"]
    store = _get_discovery_store()
    if request.method == "GET":
        status_filter = (request.args.get("status") or "").strip() or None
        topics = store.list_topics(uid, status=status_filter)
        return jsonify({"status": "success", "topics": topics, "count": len(topics)})

    if request.method == "DELETE":
        body = request.get_json(silent=True) or {}
        topic_id = (request.args.get("id") or body.get("id") or "").strip()
        if not topic_id:
            return jsonify({"status": "error", "error": "missing_id", "message": "Topic id is required."}), 400
        ok = store.delete_topic(uid, topic_id)
        if not ok:
            return jsonify({"status": "error", "error": "not_found", "message": "Topic not found."}), 404
        return jsonify({"status": "success", "deleted": topic_id})

    body = request.get_json(silent=True) or {}
    topic = (body.get("topic") or "").strip()
    try:
        priority = int(body.get("priority", 60))
    except (TypeError, ValueError):
        priority = 60
    try:
        item, created = store.add_topic(uid, topic, origin="user", priority=priority)
        return jsonify({"status": "success", "topic": item, "created": created}), (201 if created else 200)
    except ValueError as err:
        return jsonify({"status": "error", "error": "invalid_topic", "message": str(err)}), 400


@app.route("/discovery/topics/<topic_id>", methods=["DELETE"])
@app.route("/api/discovery/topics/<topic_id>", methods=["DELETE"])
@require_auth
def discovery_topic_delete(user, topic_id):
    """Delete a user's Discovery research topic by ID."""
    uid = user["id"]
    ok = _get_discovery_store().delete_topic(uid, topic_id)
    if not ok:
        return jsonify({"status": "error", "error": "not_found", "message": "Topic not found."}), 404
    return jsonify({"status": "success", "deleted": topic_id})


@app.route("/discovery/runs", methods=["GET"])
@app.route("/api/discovery/runs", methods=["GET"])
@require_auth
def discovery_runs(user):
    """List recent Discovery background/manual runs for the authenticated user."""
    uid = user["id"]
    try:
        limit = max(1, min(100, int(request.args.get("limit", 30))))
    except (TypeError, ValueError):
        limit = 30
    runs = _get_discovery_store().list_runs(uid, limit=limit)
    return jsonify({"status": "success", "runs": runs, "count": len(runs)})


@app.route("/api/reminders", methods=["GET", "POST"])
@require_auth
def api_reminders(user):
    """List or create prospective reminders scoped to authenticated user."""
    uid = user["id"]
    engine = _get_memory_engine()
    if request.method == "GET":
        status_filter = request.args.get("status") or None
        reminders = engine.list_reminders(uid, status=status_filter)
        return jsonify({"status": "success", "reminders": reminders})

    body = request.get_json(silent=True) or {}
    text = (body.get("text") or "").strip()
    due_at = body.get("due_at")
    if not text or due_at is None:
        return jsonify({"status": "error", "error": "text and due_at are required"}), 400
    res = engine.create_reminder(
        user_id=uid,
        text=text,
        due_at=due_at,
        recurrence=body.get("recurrence"),
        channel=body.get("channel"),
        urgent=bool(body.get("urgent", False)),
    )
    if res.get("status") != "success":
        return jsonify(res), 400
    return jsonify(res), 201


@app.route("/api/reminders/<reminder_id>", methods=["PATCH", "DELETE"])
@require_auth
def api_reminder_item(user, reminder_id):
    """Update status/snooze or cancel a reminder belonging to the authenticated user."""
    uid = user["id"]
    engine = _get_memory_engine()
    if request.method == "DELETE":
        updated = engine.store.update_reminder(uid, reminder_id, status="cancelled")
        if not updated:
            return jsonify({"status": "error", "error": "Reminder not found"}), 404
        return jsonify({"status": "success", "reminder": updated.to_dict()})

    body = request.get_json(silent=True) or {}
    if body.get("snooze_seconds"):
        rem = engine.scheduler.snooze_reminder(uid, reminder_id=reminder_id, duration_seconds=int(body["snooze_seconds"]))
        if not rem:
            return jsonify({"status": "error", "error": "Reminder not found"}), 404
        return jsonify({"status": "success", "reminder": rem.to_dict()})

    updated = engine.store.update_reminder(
        uid,
        reminder_id,
        status=body.get("status"),
        due_at=body.get("due_at"),
        text=body.get("text"),
    )
    if not updated:
        return jsonify({"status": "error", "error": "Reminder not found"}), 404
    return jsonify({"status": "success", "reminder": updated.to_dict()})


@app.route("/api/history", methods=["GET", "DELETE"])
@require_auth
def api_history(user):
    """Fetches or clears conversation history from MemoryEngine scoped strictly to the authenticated user."""
    uid = user["id"]
    engine = _get_memory_engine()
    if request.method == "DELETE":
        engine.clear_history(uid)
        return jsonify({"status": "success", "message": "Conversation history cleared."})
    history = engine.get_history(uid, limit=100)
    return jsonify({"status": "success", "history": history})


@app.route("/api/settings", methods=["GET", "POST"])
@require_auth
def api_user_settings(user):
    """Fetches or saves personal user settings/preferences."""
    uid = user["id"]
    if request.method == "POST":
        settings_data = request.json or {}
        existing = db.get_user_settings(uid) or {}
        existing.update(settings_data)
        db.set_user_settings(uid, existing)
        return jsonify({"status": "success", "settings": existing})
    return jsonify({"status": "success", "settings": db.get_user_settings(uid)})


# =====================================================================
# VOICE MODE CONTROL API (used by the Web HUD toggles)
# =====================================================================
@app.route("/api/voice/status", methods=["GET"])
def api_voice_status():
    """Returns the current voice mode and dialogue state."""
    if not kernel or not hasattr(kernel, "wake_word_service"):
        return jsonify({"running": False, "mode": "off", "state": "off"})
    wws = kernel.wake_word_service
    mode = "off"
    state = "idle"
    if wws.running:
        mode = getattr(wws, "mode", "adaptive")
        state = getattr(wws, "state", "standby")
    return jsonify({"running": wws.running, "mode": mode, "state": state})


@app.route("/api/voice/control", methods=["POST"])
def api_voice_control():
    """
    Control the WakeWordService from the Web HUD.

    Expected JSON body:
        { "action": "start_adaptive" }  — start adaptive conversational runtime (dynamic turn-taking)
        { "action": "start_wakeword" }  — start in strict wake-word mode ("Hey AIVA")
        { "action": "start_allvoice" }  — start in continuous all-voice mode
        { "action": "stop" }            — disable voice listening entirely
    """
    if not kernel or not hasattr(kernel, "wake_word_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503

    data = request.json or {}
    action = data.get("action", "").strip().lower()
    wws = kernel.wake_word_service

    if action == "stop":
        wws.stop()
        return jsonify({"status": "ok", "mode": "off", "state": "off"})

    elif action in ("start_adaptive", "start_wakeword", "start_allvoice"):
        target_mode = "adaptive"
        if action == "start_wakeword":
            target_mode = "wakeword"
        elif action == "start_allvoice":
            target_mode = "allvoice"

        if wws.running:
            if getattr(wws, "mode", "") == target_mode:
                return jsonify({"status": "already_running", "mode": target_mode, "state": getattr(wws, "state", "standby")})
            wws.stop()
            import time; time.sleep(0.3)

        wws.start_background(loop=kernel_loop, mode=target_mode)
        return jsonify({"status": "ok", "mode": target_mode, "state": getattr(wws, "state", "standby")})

    else:
        return jsonify({"status": "error", "message": f"Unknown action '{action}'"}), 400

@app.route("/api/voice/transcribe", methods=["POST"])
def api_voice_transcribe():
    """
    Transcribes audio from the Web HUD / Electron desktop app using Groq whisper-large-v3.
    """
    auth_user = get_authenticated_user()
    if not auth_user:
        return jsonify({"status": "error", "error": "Authentication required"}), 401

    audio_bytes = None
    filename = "speech.webm"

    if "audio" in request.files:
        f = request.files["audio"]
        audio_bytes = f.read()
        filename = f.filename or "speech.webm"
    elif request.data:
        audio_bytes = request.data
        ctype = request.content_type or ""
        if "wav" in ctype:
            filename = "speech.wav"
        elif "mp4" in ctype:
            filename = "speech.mp4"
        elif "ogg" in ctype:
            filename = "speech.ogg"

    if not audio_bytes:
        return jsonify({"status": "error", "error": "No audio data provided"}), 400

    try:
        import time
        t0 = time.perf_counter()
        from core.shared.config_loader import load_secrets
        import groq

        secrets = load_secrets()
        keys = secrets.get("groq_api_keys", [])
        if not keys and secrets.get("groq_api_key"):
            keys = [secrets.get("groq_api_key")]

        if not keys:
            return jsonify({"status": "error", "error": "No Groq API keys configured for transcription"}), 500

        transcript_text = ""
        last_err = None
        for key in keys:
            try:
                client = groq.Groq(api_key=key)
                transcription = client.audio.transcriptions.create(
                    file=(filename, audio_bytes),
                    model="whisper-large-v3"
                )
                transcript_text = getattr(transcription, 'text', str(transcription)).strip()
                duration_ms = (time.perf_counter() - t0) * 1000
                print(f"[VoicePipeline] stage=stt bytes={len(audio_bytes)} duration_ms={duration_ms:.1f} status=ok")
                if transcript_text:
                    break
            except Exception as e:
                last_err = e
                continue

        if not transcript_text and last_err:
            raise last_err

        return jsonify({"status": "success", "text": transcript_text})
    except Exception as e:
        print(f"[Voice Transcribe Error]: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500


@app.route("/api/voice/tts", methods=["GET", "POST"])
def api_voice_tts():
    """
    Streams Microsoft Edge Neural voice MP3 audio for given text.
    """
    text_input = ""
    if request.method == "POST":
        data = request.json or {}
        text_input = data.get("text", "")
    else:
        text_input = request.args.get("text", "")

    if not text_input:
        return jsonify({"status": "error", "error": "Missing text"}), 400

    clean_text = _clean_for_speech(text_input)
    if not clean_text:
        return jsonify({"status": "error", "error": "No speakable text"}), 400

    try:
        import io
        from services.voice_service import _has_telugu_script, VOICE_MOHAN, VOICE_PRABHAT, RATE_PRABHAT, RATE_MOHAN, PITCH_PRABHAT, PITCH_MOHAN

        voice = VOICE_MOHAN if _has_telugu_script(clean_text) else VOICE_PRABHAT
        rate = RATE_MOHAN if _has_telugu_script(clean_text) else RATE_PRABHAT
        pitch = PITCH_MOHAN if _has_telugu_script(clean_text) else PITCH_PRABHAT

        audio_bytes = run_async(kernel.voice_service._generate_edge_tts_bytes(
            clean_text, voice, rate, pitch
        ), timeout=8.0)

        if not audio_bytes:
            return jsonify({"status": "error", "error": "Failed to synthesize audio"}), 500

        return send_file(
            io.BytesIO(audio_bytes),
            mimetype="audio/mpeg",
            as_attachment=False,
            download_name="speech.mp3"
        )
    except Exception as e:
        print(f"[TTS Stream Error]: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500



# =====================================================================
# ALEXA SKILL WEBHOOK ENDPOINT
# =====================================================================
@app.route("/alexa", methods=["GET", "POST"])
def alexa_webhook():
    if request.method == "GET":
        return jsonify({
            "status": "ready",
            "message": "AIVA Alexa Webhook is active and waiting for Alexa POST requests."
        })

    data = request.json or {}
    req = data.get("request", {})
    req_type = req.get("type", "")

    print(f"\n[Alexa] Received Request Type: {req_type}")

    # 1. Launch Request ("Alexa, open AIVA")
    if req_type == "LaunchRequest":
        user_name = "Charan"
        try:
            uid = getattr(kernel, "active_user_id", None)
            user_name = kernel.memory_engine.get_user_display_name(uid) or "Charan"
        except Exception:
            pass

        greeting = f"AIVA is online and connected to your PC. How can I assist you today, {user_name}?"
        reprompt = "I'm listening. You can ask me to open apps, do research, or manage your memory."
        return jsonify(build_alexa_response(greeting, should_end_session=False, reprompt_text=reprompt))

    # 2. Intent Request
    elif req_type == "IntentRequest":
        intent = req.get("intent", {})
        intent_name = intent.get("name", "")
        print(f"[Alexa] Intent: {intent_name}")

        # Stop / Cancel Intents
        if intent_name in {"AMAZON.StopIntent", "AMAZON.CancelIntent"}:
            return jsonify(build_alexa_response("AIVA session ended. Goodbye!", should_end_session=True))

        # Help Intent
        if intent_name == "AMAZON.HelpIntent":
            help_text = (
                "I am AIVA, your autonomous PC assistant. You can ask me to open applications, "
                "search YouTube or Google, conduct deep web research, or take notes. What would you like me to do?"
            )
            return jsonify(build_alexa_response(help_text, should_end_session=False, reprompt_text="What would you like me to do?"))

        # Catch-All Prompt Intent or Fallback Intent
        query = ""
        slots = intent.get("slots", {})
        if "query" in slots and slots["query"].get("value"):
            query = slots["query"]["value"]
        elif intent_name == "AMAZON.FallbackIntent":
            query = req.get("dialogState", "") or ""

        if not query:
            return jsonify(build_alexa_response("I didn't catch that. Could you please say that again?", should_end_session=False))

        print(f"[Alexa Prompt]: '{query}'")

        try:
            active_uid = getattr(kernel, "active_user_id", None) if kernel else None
            if not active_uid:
                return jsonify(build_alexa_response("Please authenticate an active AIVA user session before issuing commands.", should_end_session=False))

            # Process query through AIVA without PC TTS (since Echo will speak the response)
            result = run_async(
                kernel.input_handler.process_query(
                    query,
                    speak=False,
                    user_id=active_uid,
                    channel="voice",
                )
            )
            response_text = result.get("response", "Command executed.")
            should_end = result.get("should_end_session", False)
            reprompt = "What else can I help you with?" if not should_end else None

            return jsonify(build_alexa_response(response_text, should_end_session=should_end, reprompt_text=reprompt))

        except Exception as e:
            print(f"[Alexa Error] Failed to process query: {e}")
            return jsonify(build_alexa_response("I ran into an issue executing that command on your PC. Please check the terminal logs.", should_end_session=False))

    # 3. Session Ended Request
    elif req_type == "SessionEndedRequest":
        print("[Alexa] Session ended by user or timeout.")
        return jsonify({"version": "1.0", "response": {}})

    return jsonify(build_alexa_response("I didn't understand that request.", should_end_session=False))


# =====================================================================
# SIMPLE REST WEBHOOK (For direct HTTP calls / IFTTT / Alexa Routines)
# =====================================================================
@app.route("/command", methods=["POST"])
@require_auth
def direct_command(user):
    data = request.json or {}
    msg = data.get("message") or data.get("query") or ""

    if not msg:
        return jsonify({"status": "error", "message": "Missing 'message' field"}), 400

    try:
        result = run_async(
            kernel.input_handler.process_query(
                msg,
                speak=True,
                user_id=user["id"],
                channel="hud",
            )
        )
        return jsonify({
            "status": "success",
            "query": msg,
            "response": result.get("response", ""),
            "route": result.get("route", "")
        })
    except Exception as e:
        return jsonify({"status": "error", "error": str(e)}), 500


# =====================================================================
# WHATSAPP CHANNEL ENDPOINTS
# =====================================================================
def _check_internal_bridge_auth():
    client_ip = request.remote_addr or ""
    if client_ip not in ("127.0.0.1", "::1", "localhost"):
        return jsonify({"error": "forbidden", "message": "Localhost only"}), 403

    from services.whatsapp_service import verify_bridge_secret
    secret = request.headers.get("X-Bridge-Secret", "")
    if not verify_bridge_secret(secret):
        return jsonify({"error": "unauthorized", "message": "Invalid bridge secret"}), 401

    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"error": "service_unavailable", "message": "Kernel WhatsApp service not ready"}), 503
    return None


@app.route("/internal/whatsapp/inbound", methods=["POST"])
def internal_whatsapp_inbound():
    """
    Inbound webhook exclusively for the local Baileys Node bridge.
    Rejects non-localhost callers and validates X-Bridge-Secret.
    """
    err_resp = _check_internal_bridge_auth()
    if err_resp is not None:
        return err_resp

    payload = request.get_json(silent=True) or {}

    if kernel_loop and kernel_loop.is_running():
        asyncio.run_coroutine_threadsafe(kernel.whatsapp_service.handle_inbound(payload), kernel_loop)
    else:
        run_async(kernel.whatsapp_service.handle_inbound(payload))

    return jsonify({"status": "received"}), 200


@app.route("/internal/whatsapp/archive", methods=["POST"])
def internal_whatsapp_archive():
    """Archive outbound/history-synced WhatsApp messages exclusively from local Baileys bridge."""
    err_resp = _check_internal_bridge_auth()
    if err_resp is not None:
        return err_resp

    payload = request.get_json(silent=True) or {}
    items = payload.get("messages") if isinstance(payload, dict) else []
    res = kernel.whatsapp_service.archive_messages(list(items or []))
    return jsonify({"status": "ok", **res}), 200


@app.route("/internal/whatsapp/pending-phones", methods=["GET"])
def internal_whatsapp_pending_phones():
    """Loopback-only bridge endpoint listing unmapped Entry B / linked phones for USync LID lookup."""
    from services.whatsapp_service import verify_bridge_secret
    provided_secret = request.headers.get("X-Bridge-Secret", "")
    if not verify_bridge_secret(provided_secret):
        return jsonify({"status": "error", "message": "Unauthorized bridge secret"}), 401
    phones = db.list_pending_phones_for_lid_sync()
    return jsonify({"status": "ok", "phones": phones}), 200


@app.route("/api/whatsapp/status", methods=["GET"])
@require_auth
def api_whatsapp_status(user):
    """Returns WhatsApp connection, pairing, and link status for authenticated user."""
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503
    status = run_async(kernel.whatsapp_service.get_user_status(user["id"], user=user))
    return jsonify({"status": "success", "data": status})


@app.route("/api/whatsapp/pair/start", methods=["POST"])
@require_auth
def api_whatsapp_pair_start(user):
    """Starts Baileys WhatsApp device pairing mode (admin only)."""
    if not is_admin_user(user):
        return jsonify({"status": "error", "error": "forbidden", "message": "Admin access required."}), 403
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503
    data = request.json or {}
    mode = data.get("mode", "qr")
    phone = data.get("phone", "")
    code, body = run_async(
        kernel.whatsapp_service.start_bridge_pairing(user, mode=mode, raw_phone=phone),
        timeout=15.0,
    )
    return jsonify(body), code


@app.route("/api/whatsapp/pair/cancel", methods=["POST"])
@require_auth
def api_whatsapp_pair_cancel(user):
    """Cancels an in-progress WhatsApp bridge pairing session (admin only)."""
    if not is_admin_user(user):
        return jsonify({"status": "error", "error": "forbidden", "message": "Admin access required."}), 403
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503
    code, body = run_async(kernel.whatsapp_service.cancel_bridge_pairing(user), timeout=10.0)
    return jsonify(body), code


@app.route("/api/whatsapp/pair/logout", methods=["POST"])
@require_auth
def api_whatsapp_pair_logout(user):
    """Logs out the active Baileys session and clears credentials (admin only)."""
    if not is_admin_user(user):
        return jsonify({"status": "error", "error": "forbidden", "message": "Admin access required."}), 403
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503
    code, body = run_async(kernel.whatsapp_service.logout_bridge(user), timeout=10.0)
    return jsonify(body), code


@app.route("/api/whatsapp/link/start", methods=["POST"])
@require_auth
def api_whatsapp_link_start(user):
    """Generates a 6-digit link OTP code for linking a WhatsApp number."""
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503
    data = request.json or {}
    phone = data.get("phone", "")
    try:
        res = kernel.whatsapp_service.start_link(user["id"], phone)
        return jsonify({"status": "success", "data": res})
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400


@app.route("/api/whatsapp/link/verify-outbound", methods=["POST"])
@require_auth
def api_whatsapp_link_verify_outbound(user):
    """Verifies an outbound 6-digit code submitted in the HUD (when WHATSAPP_VERIFY_MODE=outbound)."""
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503
    data = request.json or {}
    code = str(data.get("code") or "").strip()
    if not code:
        return jsonify({"status": "error", "message": "Verification code is required"}), 400
    ok, msg, extra = kernel.whatsapp_service.verify_outbound_hud_code(user["id"], code)
    if ok:
        return jsonify({"status": "success", "message": msg, **extra})
    return jsonify({"status": "error", "message": msg}), 400


@app.route("/api/whatsapp/session/end", methods=["POST"])
@require_auth
def api_whatsapp_session_end(user):
    """Ends the user's active WhatsApp session immediately (sets state to INACTIVE)."""
    db.set_whatsapp_session_state(user["id"], "INACTIVE")
    invalidate_user_gate_cache(user["id"])
    return jsonify({"status": "success", "session_state": "INACTIVE"})


@app.route("/api/whatsapp/test", methods=["POST"])
@require_auth
def api_whatsapp_test(user):
    """Sends a test message to the authenticated user's own verified personal number."""
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503
    link = db.get_verified_link_for_user(user["id"])
    if not link or not link.get("phone_e164"):
        return jsonify({"status": "error", "message": "No verified personal WhatsApp number linked."}), 400
    res = run_async(
        kernel.whatsapp_service.notifier.notify_user(
            user["id"], "AIVA test message: your WhatsApp channel is connected.", urgency="urgent"
        ),
        timeout=10.0,
    )
    if isinstance(res, dict) and res.get("status") in ("success", "sent", "ok"):
        return jsonify({"status": "success", "message": "Test message sent to your verified WhatsApp number."})
    reason = ""
    if isinstance(res, dict):
        reason = (res.get("error") or res.get("message") or res.get("status") or "").strip()
    if not reason or reason == "error":
        reason = "unknown_error"
    return jsonify({"status": "error", "message": f"Test failed: {reason}"}), 502


@app.route("/api/whatsapp/inbox/summary", methods=["GET"])
@require_auth
def api_whatsapp_inbox_summary(user):
    """Metadata-only unread counts grouped by sender (never returns message bodies)."""
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503
    sender = (request.args.get("sender") or "").strip() or None
    res = kernel.whatsapp_service.get_inbox_status(user["id"], sender=sender, turn_origin="user_explicit")
    return jsonify(res)


@app.route("/api/whatsapp/link/unlink", methods=["POST"])
@require_auth
def api_whatsapp_link_unlink(user):
    """Unlinks a phone number from the user account."""
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503
    data = request.json or {}
    phone = data.get("phone", "")
    unlinked = kernel.whatsapp_service.unlink_number(user["id"], phone)
    return jsonify({"status": "success", "unlinked": unlinked})


@app.route("/api/whatsapp/contacts", methods=["GET", "POST"])
@require_auth
def api_whatsapp_contacts(user):
    """Lists or adds WhatsApp contacts scoped to authenticated user."""
    uid = user["id"]
    if request.method == "POST":
        data = request.json or {}
        display_name = data.get("display_name", "").strip()
        phone = data.get("phone", "").strip()
        aliases = data.get("aliases", [])
        trusted = bool(data.get("trusted", True))
        is_self = bool(data.get("is_self", False))
        notify_inbound = data.get("notify_inbound")
        priority = data.get("priority")

        if not display_name or not phone:
            return jsonify({"status": "error", "message": "Display name and phone are required"}), 400

        contact = db.add_whatsapp_contact(
            user_id=uid,
            display_name=display_name,
            phone_e164=phone,
            aliases=aliases,
            is_self=is_self,
            trusted=trusted
        )
        if notify_inbound is not None or priority is not None:
            updated = db.update_whatsapp_contact(
                user_id=uid,
                contact_id=contact["id"],
                notify_inbound=bool(notify_inbound) if notify_inbound is not None else None,
                priority=bool(priority) if priority is not None else None,
            )
            if updated:
                contact = updated
        return jsonify({"status": "success", "contact": contact})

    contacts = db.get_whatsapp_contacts(uid)
    return jsonify({"status": "success", "contacts": contacts})


@app.route("/api/whatsapp/contacts/<contact_id>", methods=["PUT", "DELETE"])
@require_auth
def api_whatsapp_contact_detail(user, contact_id):
    """Updates or deletes a specific WhatsApp contact scoped to user."""
    uid = user["id"]
    if request.method == "DELETE":
        deleted = db.delete_whatsapp_contact(uid, contact_id)
        return jsonify({"status": "success", "deleted": deleted})

    data = request.json or {}
    updated = db.update_whatsapp_contact(
        user_id=uid,
        contact_id=contact_id,
        display_name=data.get("display_name"),
        phone_e164=data.get("phone"),
        aliases=data.get("aliases"),
        trusted=data.get("trusted"),
        is_self=data.get("is_self"),
        notify_inbound=data.get("notify_inbound"),
        priority=data.get("priority"),
    )
    if not updated:
        return jsonify({"status": "error", "message": "Contact not found"}), 404
    return jsonify({"status": "success", "contact": updated})


@app.route("/api/whatsapp/messages", methods=["GET"])
@require_auth
def api_whatsapp_messages(user):
    """Read or search stored WhatsApp messages scoped strictly to authenticated user."""
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503

    uid = user["id"]
    query = (request.args.get("q") or "").strip()
    contact = (request.args.get("contact") or "").strip() or None
    unread_only = (request.args.get("unread_only") or "").strip().lower() in ("1", "true", "yes")
    try:
        limit = max(1, min(int(request.args.get("limit", 15)), 50))
    except (TypeError, ValueError):
        limit = 15
    try:
        hb_raw = request.args.get("hours_back")
        hours_back = max(1, int(hb_raw)) if hb_raw else None
    except (TypeError, ValueError):
        hours_back = None

    if query:
        res = kernel.whatsapp_service.search_messages(
            uid, query, contact=contact, hours_back=hours_back, limit=limit
        )
    else:
        res = kernel.whatsapp_service.read_messages(
            uid, contact=contact, unread_only=unread_only, hours_back=hours_back, limit=limit
        )
    return jsonify(res)


@app.route("/api/whatsapp/messages/read", methods=["POST"])
@require_auth
def api_whatsapp_messages_read(user):
    """Mark stored WhatsApp messages read strictly for authenticated user."""
    if not kernel or not hasattr(kernel, "whatsapp_service"):
        return jsonify({"status": "error", "message": "Kernel not ready"}), 503

    data = request.json or {}
    contact = (data.get("contact") or "").strip() or None
    message_ids = data.get("message_ids")
    if isinstance(message_ids, list):
        message_ids = [str(m) for m in message_ids]
    else:
        message_ids = None

    res = kernel.whatsapp_service.mark_messages_read(
        user["id"], contact=contact, message_ids=message_ids
    )
    return jsonify(res)


# =====================================================================
# ADMIN RBAC & ACCESS GOVERNANCE ROUTES (STRICT ADMIN ONLY)
# =====================================================================
def _admin_forbidden_resp():
    return jsonify({"status": "error", "error": "forbidden", "message": "Admin access required."}), 403


def _admin_user_action(actor, uid: str, verb: str):
    if kernel and hasattr(kernel, "whatsapp_service") and kernel.whatsapp_service:
        res = kernel.whatsapp_service.execute_admin_command(actor["id"], f"{verb} {uid}")
        status = res.get("status")
        if status == "success":
            invalidate_user_gate_cache(uid)
            return jsonify({"status": "success", "message": res.get("message", "Done.")}), 200
        code = 403 if status == "forbidden" else (404 if status == "not_found" else 400)
        return jsonify({"status": "error", "message": res.get("message", "Action failed.")}), code

    # DB-only fallback if kernel not running in unit tests
    from services.whatsapp_config import get_wa_config
    cfg = get_wa_config()
    target = db.get_user_by_id(uid)
    if not target:
        return jsonify({"status": "error", "message": "User not found."}), 404
    if is_admin_user(target, cfg) and verb in ("deny", "revoke"):
        return jsonify({"status": "error", "message": "Cannot revoke or deny configured admin."}), 400
    if verb == "approve":
        db.set_user_gate_state(
            uid, "active", approved_by=actor["id"], approved_at=time.time(), access_epoch=cfg.access_epoch, is_active=1
        )
        db.record_admin_audit(actor["id"], "approve_user", uid)
        invalidate_user_gate_cache(uid)
        _deliver_to_hud(uid, {"type": "verification_unlocked", "gate_state": "active"})
        return jsonify({"status": "success", "message": "User approved."}), 200

    db.set_user_gate_state(uid, "revoked", blocked_reason=verb, is_active=0, bump_token_version=True)
    db.revoke_all_user_tokens(uid)
    db.set_whatsapp_session_state(uid, "INACTIVE")
    db.record_admin_audit(actor["id"], f"{verb}_user", uid)
    invalidate_user_sessions(uid, reason="revoked")
    return jsonify({"status": "success", "message": f"User {verb}d."}), 200


@app.route("/api/admin/users", methods=["GET"])
@require_auth
def api_admin_users(user):
    if not is_admin_user(user):
        return _admin_forbidden_resp()
    users = db.list_all_users_admin_summary()
    unknown_24h = db.get_unknown_sender_count(86400)
    blocked = db.list_blocked_numbers()
    return jsonify({
        "status": "success",
        "users": users,
        "unknown_sender_24h": unknown_24h,
        "blocked_numbers": blocked,
    })


@app.route("/api/admin/users/<uid>/approve", methods=["POST"])
@require_auth
def api_admin_approve_user(user, uid):
    if not is_admin_user(user):
        return _admin_forbidden_resp()
    return _admin_user_action(user, uid, "approve")


@app.route("/api/admin/users/<uid>/deny", methods=["POST"])
@require_auth
def api_admin_deny_user(user, uid):
    if not is_admin_user(user):
        return _admin_forbidden_resp()
    return _admin_user_action(user, uid, "deny")


@app.route("/api/admin/users/<uid>/revoke", methods=["POST"])
@require_auth
def api_admin_revoke_user(user, uid):
    if not is_admin_user(user):
        return _admin_forbidden_resp()
    return _admin_user_action(user, uid, "revoke")


@app.route("/api/admin/numbers/block", methods=["POST"])
@require_auth
def api_admin_block_number(user):
    if not is_admin_user(user):
        return _admin_forbidden_resp()
    data = request.json or {}
    raw_phone = str(data.get("phone") or "").strip()
    if not raw_phone:
        return jsonify({"status": "error", "message": "Phone number required."}), 400
    if kernel and hasattr(kernel, "whatsapp_service") and kernel.whatsapp_service:
        res = kernel.whatsapp_service.execute_admin_command(user["id"], f"block {raw_phone}")
        if res.get("status") == "success":
            return jsonify({"status": "success", "message": res.get("message", "Blocked.")})
        return jsonify({"status": "error", "message": res.get("message", "Unable to block number.")}), 400

    from services.whatsapp_config import get_wa_config, normalize_phone, mask_phone
    cfg = get_wa_config()
    phone = normalize_phone(raw_phone)
    if not phone or (cfg.aiva_whatsapp_number and phone == cfg.aiva_whatsapp_number):
        return jsonify({"status": "error", "message": "Invalid or protected phone number."}), 400
    link = db.get_whatsapp_link_by_phone(phone)
    target_uid = link["user_id"] if link else ""
    if target_uid:
        t_user = db.get_user_by_id(target_uid)
        if is_admin_user(t_user, cfg):
            return jsonify({"status": "error", "message": "Cannot block configured admin number."}), 400
        db.set_user_gate_state(target_uid, "blocked", blocked_reason="admin_blocked", is_active=0, bump_token_version=True)
        db.revoke_all_user_tokens(target_uid)
        db.set_whatsapp_session_state(target_uid, "INACTIVE")
        invalidate_user_sessions(target_uid, reason="blocked")
    db.block_number(phone, blocked_by=user["id"], reason="admin_hud")
    db.record_admin_audit(user["id"], "block_number", target_uid)
    return jsonify({"status": "success", "message": f"Blocked number {mask_phone(phone)}."})


@app.route("/api/admin/numbers/unblock", methods=["POST"])
@require_auth
def api_admin_unblock_number(user):
    if not is_admin_user(user):
        return _admin_forbidden_resp()
    data = request.json or {}
    raw_phone = str(data.get("phone") or "").strip()
    phone_token = str(data.get("phone_token") or "").strip()
    if not raw_phone and not phone_token:
        return jsonify({"status": "error", "message": "Phone number or token required."}), 400
    from services.whatsapp_config import mask_phone, normalize_phone
    ok = db.unblock_number(raw_phone, phone_token=phone_token)
    label = mask_phone(normalize_phone(raw_phone)) if raw_phone else phone_token
    db.record_admin_audit(user["id"], "unblock_number", label)
    return jsonify({"status": "success" if ok else "not_found", "unblocked": ok})


@app.route("/api/admin/audit-logs", methods=["GET"])
@require_auth
def api_admin_audit_logs(user):
    if not is_admin_user(user):
        return _admin_forbidden_resp()
    try:
        limit = max(1, min(int(request.args.get("limit", 100)), 250))
    except (TypeError, ValueError):
        limit = 100
    logs = db.list_admin_audit_logs(limit=limit)
    return jsonify({"status": "success", "logs": logs})


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "healthy",
        "kernel_active": kernel is not None and kernel.running,
        "devices_online": len(device_channel._connections) if device_channel else 0
    })


# =====================================================================
# SERVER LIFECYCLE & INITIALIZATION
# =====================================================================
def start_kernel_background():
    global kernel, kernel_loop
    kernel_loop = asyncio.new_event_loop()
    asyncio.set_event_loop(kernel_loop)
    kernel = AIVAKernel(db=db, device_manager=device_manager, device_channel=device_channel)
    kernel.device_channel = device_channel
    kernel.artifact_service = artifact_service
    kernel.memory_engine.scheduler.hud_deliver = _deliver_to_hud
    if getattr(kernel, "outcome_reporter", None):
        kernel.outcome_reporter.hud_deliver = _deliver_to_hud
    if getattr(kernel, "whatsapp_service", None):
        kernel.whatsapp_service.hud_deliver = _deliver_to_hud
        kernel.whatsapp_service.session_invalidator = invalidate_user_sessions
    device_channel.set_event_loop(kernel_loop)
    device_channel.start_liveness_reaper()

    def _artifact_purge_loop():
        while True:
            time.sleep(3600)
            try:
                artifact_service.purge_expired_artifacts()
            except Exception:
                pass

    threading.Thread(target=_artifact_purge_loop, daemon=True, name="aiva-artifact-purge").start()

    kernel_loop.run_until_complete(kernel.start_server())
    # Start the adaptive voice runtime (listens on mic if available, harmlessly skips if headless)
    try:
        kernel.start_voice_mode(mode="adaptive")
    except Exception as e:
        print(f"[Warning] Headless server - voice mode not started: {e}")
    kernel_loop.run_forever()


def main():
    global kernel_thread
    print("=" * 50)
    print("🚀 AIVA ALEXA & WEBHOOK SERVER")
    print("=" * 50)
    print("[1/2] Initializing AIVA Runtime Kernel in background...")

    kernel_thread = threading.Thread(target=start_kernel_background, daemon=True)
    kernel_thread.start()

    # Wait briefly for kernel to initialize
    import time
    time.sleep(2)

    print("[2/2] Starting Flask HTTP Server on port 5000...")
    print("📌 Alexa Endpoint: http://localhost:5000/alexa")
    print("📌 REST Endpoint:  http://localhost:5000/command")
    print("📌 Health Check:   http://localhost:5000/health")
    print("=" * 50)

    host = os.getenv("AIVA_HOST", "0.0.0.0")
    port = int(os.getenv("AIVA_PORT", "5000"))
    app.run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()