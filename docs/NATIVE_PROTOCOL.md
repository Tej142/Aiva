# AIVA Native Windows Client & Backend Protocol Specification

**Verified against:** [aiva_server.py](file:///d:/aiva/aiva_server.py), [auth_service.py](file:///d:/aiva/services/auth_service.py), [device_channel.py](file:///d:/aiva/services/device_channel.py), [device_manager.py](file:///d:/aiva/services/device_manager.py), [whatsapp_service.py](file:///d:/aiva/services/whatsapp_service.py), and the Electron reference client ([index.js](file:///d:/aiva/windows-agent/src/main/index.js), [ws-client.js](file:///d:/aiva/windows-agent/src/main/ws-client.js), [executor.js](file:///d:/aiva/windows-agent/src/main/executor.js), [permissions.js](file:///d:/aiva/windows-agent/src/main/permissions.js), [secure-store.js](file:///d:/aiva/windows-agent/src/main/secure-store.js)).

**Default Cloud URL:** `https://aivaserve.duckdns.org` (HTTPS/WSS required for packaged builds).

---

## 1. Authentication & Registration (Email OTP via Brevo)

| Endpoint | Method | Auth | Request JSON | Success Response (`200`) / Notes |
| --- | --- | --- | --- | --- |
| `/api/auth/register` | `POST` | None | `{"email": str, "name"?: str}` | `{"status": "success", "message": str}`. Sends 6-digit numeric OTP (10 min TTL, max 5 attempts; rate-limit 3/600s per email, 10/600s per IP). Rejects `*@wa.invalid`. |
| `/api/auth/login` | `POST` | None | `{"email": str}` | `{"status": "success", "message": str}`. Sends 6-digit OTP via Brevo SMTP API (`auth_service.py`). |
| `/api/auth/verify-otp` | `POST` | None | `{"email": str, "otp": str, "name"?: str}` | `{"status": "success", "message": str, "user": {...}, "tokens": {"access_token", "refresh_token", "token_type": "Bearer", "expires_in"}}`. Also sets `aiva_access_token` & `aiva_refresh_token` cookies. Access JWT HS256 (default 30d), refresh 64-char hex (30d). |
| `/api/auth/refresh` | `POST` | None | `{"refresh_token": str}` (or cookie) | `{"status": "success", "message": str, "tokens": {...}}`. Rotates refresh token; `401` if invalid/revoked. |
| `/api/auth/logout` | `POST` | None | `{"refresh_token"?: str}` | `{"status": "success", "message": str}`. Revokes the supplied refresh token in SQLite. |
| `/api/auth/me` | `GET` | Bearer / `X-Device-Token` | — | `{"status": "success", "user": {"id", "email", "name", "onboarded", "gate_state", "auth_source", "is_admin", "whatsapp_linked", "verified_phone_masked", "created_at"}, "devices": [...]}`. Gate-exempt. |
| `/api/auth/onboarding` | `POST` | Bearer | `{"name"?: str}` | `{"status": "success", "message": str}`. Requires `gate_state == "active"`. |

**Gate Enforcement (`_enforce_verification_gate`):**
All `/api/*`, `/ws/*`, and `/command` requests (except gate-exempt routes `/`, `/health`, `/api/status`, `/api/releases/latest`, `/api/auth/{register,login,verify-otp,refresh,logout,me}`, `/api/whatsapp/{link/start,link/verify-outbound,link/status,status}`, `/ws/hud`) return HTTP `403` with `{"status": "error", "code": "verification_required" | "approval_required", "gate_state": str}` if `user.gate_state != "active"` or `is_active == 0`.
Admin revoke increments `users.token_version` (`tv` claim check), immediately invalidating JWT access tokens and disconnecting `/ws/hud` and `/ws/device`.

---

## 2. Device Lifecycle & Audit Endpoints

| Endpoint | Method | Auth | Request / Query | Response |
| --- | --- | --- | --- | --- |
| `/api/devices/register` | `POST` | Bearer | `{"name": str, "platform": "windows", "app_version": str}` | `{"status": "success", "device": {"id", "name", ...}, "device_token": "aiva_dev_<48hex>"}` (stored encrypted with DPAPI; never sent back by `/api/devices`). |
| `/api/devices` | `GET` | Bearer | — | `{"status": "success", "devices": [...]}` |
| `/api/devices/<device_id>` | `PATCH` | Bearer | `{"name": str}` | `{"status": "success", "device": {...}}` |
| `/api/devices/<device_id>` | `DELETE` | Bearer | — | `{"status": "success", "message": str}`. Sends `{"v": 1, "type": "revoked"}` over `/ws/device` and disconnects socket. |
| `/api/devices/audit-logs` | `GET` | Bearer | `?limit=50` | `{"status": "success", "audit_logs": [...]}` |

---

## 3. WebSocket Protocols (`/ws/device` and `/ws/hud`)

### `/ws/device` (Background Device Control Socket)
- **URL:** `wss://<host>/ws/device?token=<device_token>` (alternatively within 10s of open: `{"type": "auth", "token": "<device_token>"}`).
- **Server -> Client Messages:**
  - `{"v": 1, "type": "connected", "device_id": str, "device_name": str, "server_time": float}` (followed immediately by any `queued_device_actions`).
  - `{"v": 1, "type": "heartbeat_ack", "timestamp": float}`
  - `{"v": 1, "type": "command", "id": "<uuid>", "device_id": str, "action": str, "params": dict}`
  - `{"v": 1, "type": "error", "code": "unauthorized"|"verification_required"|"approval_required", "gate_state"?: str, "message": str}` (closes with `1008` or `4003`).
  - `{"v": 1, "type": "revoked", "message": str}`
  - HUD/scheduler notifications (`memory_notification`, `reminder`, `workflow_result`, `verification_unlocked`) are also forwarded on online device sockets.
- **Client -> Server Messages:**
  - **Heartbeat** (every `20,000 ms`): `{"v": 1, "type": "heartbeat", "timestamp": <epoch_ms>}`
  - **Ack** (on command receipt): `{"v": 1, "type": "ack", "id": "<cmd_id>"}`
  - **Result** (on completion): `{"v": 1, "type": "result", "id": "<cmd_id>", "status": "success"|"denied"|"error", "output": dict}`
- **Reconnect Backoff:** Exponential `1s -> 2s -> 4s -> 8s -> 16s -> 30s` cap. Do **not** auto-reconnect on close codes `4003` / `1008` or `"revoked"` / `"verification_required"` / `"approval_required"`.

### `/ws/hud` (Main Window Push Stream)
- **URL:** `wss://<host>/ws/hud?token=<access_token>` (or `Authorization: Bearer` / `aiva_access_token` cookie). Gate-exempt so gated accounts receive unlock notices.
- **Server -> Client Messages:**
  - `{"type": "connected", "channel": "hud", "gate_state": str}` (+ up to 5 recent `memory_notification` replays when active)
  - `{"type": "verification_unlocked", "gate_state": "active"}` / `{"type": "gate_state_updated", "gate_state": str}`
  - `{"type": "reminder", "user_id": str, "channel": str, "text": str, "timestamp": float, "speak": bool, "reminder": {...}}`
  - `{"type": "workflow_result", "text": str, "speech_text": str, "goal": str, "channel": str, "all_success": bool, "sources": [...], "speak": bool}`
  - `{"type": "session_revoked", "reason": str}`

---

## 4. Device Control Commands (`action` Registry)

Mirrors `windows-agent/src/main/executor.js` & `permissions.js`. Every command enforces:
1. Pause toggle (`control_paused` -> `status: "denied"`),
2. Capability group toggle in `permissions.json` (`permission_denied` -> `status: "denied"`),
3. Path allowlist (`%USERPROFILE%`, Desktop, Documents, Downloads) & sensitive-file exclusion (`.env`, `.key`, `.pem`, `.pfx`, `ntuser.dat`, `desktop.ini`, `thumbs.db`, dotfiles, `.ssh`, `\AppData\`).

| Action | Permission Group | Input `params` | Return `output` Schema / Behavior |
| --- | --- | --- | --- |
| `open_url` | `open_apps` | `{"url": str}` | Validates `http://`/`https://` only; opens default browser. `{"message": str}`. |
| `open_app` | `open_apps` | `{"app_name": str}` | Allowlisted map (`notepad`, `calc`/`calculator`, `chrome`/`google chrome`/`browser`, `edge`/`msedge`/`microsoft edge`, `vscode`/`code`/`visual studio code`, `explorer`, `paint`/`mspaint`, `taskmgr`, `cmd`, `terminal`, `powershell`, `spotify`, `apple music`/`applemusic`/`music`). |
| `close_app` | `open_apps` | `{"app_name": str}` | **Confirmation prompt** -> closes allowlisted process. `{"message": str}`. |
| `list_running_apps` | `open_apps` | `{}` | `{"apps": [{"name": str, "title": str}]}` |
| `media_play_pause` | `media_volume` | `{}` | Virtual key `VK_MEDIA_PLAY_PAUSE` (0xB3). `{"message": str}` |
| `media_next` | `media_volume` | `{}` | Virtual key `VK_MEDIA_NEXT_TRACK` (0xB0). `{"message": str}` |
| `media_prev` | `media_volume` | `{}` | Virtual key `VK_MEDIA_PREV_TRACK` (0xB1). `{"message": str}` |
| `volume_mute` | `media_volume` | `{}` | Native Core Audio mute toggle (`IAudioEndpointVolume`). `{"message": str}` |
| `volume_set` | `media_volume` | `{"delta"?: num, "level"?: num}` | Native Core Audio endpoint delta (`[-100, 100]`) or absolute level (`[0, 100]`). `{"message": str}` |
| `type_text` | `keyboard_input` | `{"text": str}` | Sets clipboard & simulates `Ctrl+V` on active window. `{"message": str}` |
| `press_key` | `keyboard_input` | `{"key": "enter"|"tab"|"escape"|"space"|"backspace"|"up"|"down"}` | Sends virtual key via `SendInput`. `{"message": str}` |
| `hotkey` | `keyboard_input` | `{"keys": [str]}` | Allowlisted safe modifier+key combos (e.g. `ctrl+c`, `ctrl+v`, `alt+tab`). `{"message": str}` |
| `screenshot` | `screenshot` | `{}` | Captures primary display as PNG base64. `{"message": str, "screenshot_base64": str}` |
| `lock_screen` | `lock_screen` (or `system_power`) | `{}` | Immediate `LockWorkStation()`. `{"message": "Laptop locked."}` |
| `sleep` / `hibernate` | `system_power` (default `false`) | `{}` | **Explicit UI confirmation** -> `SetSuspendState`. `{"message": str}` |
| `restart` / `shutdown` | `system_power` (default `false`) | `{}` | **Explicit UI confirmation** -> `shutdown.exe /r /t 5` or `/s /t 5`. `{"message": str}` |
| `get_device_info` | `system_info` | `{}` | `{"hostname", "platform": "win32", "uptime_hours", "cpu_cores", "memory_used_gb", "memory_total_gb", "battery": {"percent", "charging"} \| null, "message"}` |
| `list_files` | `files` | `{"folder"?, "path"?, "sort"?: "recent"|"name"|"size", "query"?, "include_dirs"?, "limit"?: 1..50}` | Safe single-dir listing. `{"folder", "total_matched", "files": [{"name", "path", "is_dir", "ext", "size_bytes", "size_human", "modified_ms", "modified_iso"}], "message"}` |
| `search_files` | `files` | `{"query": str, "folder"?, "limit"?: 1..40}` | Bounded depth-2 search across Downloads/Desktop/Documents (or `folder`). Same file schema + `"query"`. |
| `open_folder` | `files` | `{"folder"?, "path"?}` | Opens safe folder in File Explorer. `{"path", "message"}` |
| `open_file` | `files` | `{"path"?, "file_name"?, "folder"?}` | Opens safe file with default handler. `{"path", "message"}` |

*(Native extras supported safely behind allowlists/confirmations: screen brightness via WMI/DDC, Windows clipboard read/sync, and local Windows toast notifications.)*

---

## 5. Chat, Voice, Memory & Settings Endpoints

- **Chat (Sync & SSE):**
  - `POST /api/chat` -> `{"message": str, "session_id"?: str, "include_audio"?: bool}` -> `{"status": "success", "query", "response", "speech_text", "sources": [{"title", "url", "retrieved_at"}], "route", "tag", "tier", "path", "tools": [str], "timings", "should_end_session", "audio_base64"?, "screenshot_base64"?}`.
  - `POST /api/chat/stream` -> SSE events (`status`, `tool`, `delta`, `delta_reset`, `audio_chunk` (`{"index", "text", "audio_base64"}` MP3), `final`, `error`).
  - `GET|DELETE /api/history` -> `{"status": "success", "history": [{"id", "role", "message", "channel", "created_at"}]}`.
  - `POST /api/feedback` / `POST|GET|DELETE /api/agent/feedback` -> chat rating / telemetry feedback.
- **Voice:**
  - `POST /api/voice/transcribe` (Bearer, `multipart/form-data` `"audio"` field or raw `audio/wav|webm|mp4|ogg` body) -> Groq Whisper `{"status": "success", "text": str}`.
  - `GET|POST /api/voice/tts` (`{"text": str}` or `?text=...`) -> raw `audio/mpeg` (MP3 bytes via Edge Neural `en-IN-PrabhatNeural` / `te-IN-MohanNeural`).
  - `GET /api/voice/status` & `POST /api/voice/control` (`start_adaptive` | `start_wakeword` | `start_allvoice` | `stop`) — server voice-runtime toggles.
- **Memory & Reminders:**
  - `GET /api/memory?type=&q=` -> `{"memories", "grouped", "entities", "reminders", "settings", "preferred_name", "display_name", "task_patterns"}`.
  - `PATCH|DELETE /api/memory/<id>`, `POST /api/memory/forget-all` (`{"confirm": true}`), `GET /api/memory/export` (JSON attachment), `GET|PATCH /api/memory/settings`.
  - `GET|POST /api/reminders`, `PATCH|DELETE /api/reminders/<id>`.
- **Settings & Telemetry:**
  - `GET|POST /api/settings` (merges persisted user settings JSON).
  - `GET /api/status` (backend health/models) & `GET /api/telemetry?hours=24` (request counts, latencies, tool breakdown).
- **App Releases & Auto-Update:**
  - `GET /api/releases/latest` -> reads `storage/downloads/latest.json`: `{"updated_at", "platforms": {"windows": {"version", "filename", "url", "size_bytes", "size_human", "sha256", "release_date", "requirements", "notes"}, "android": {...}}}`.
- **Discovery Mode (`/discovery/*` and `/api/discovery/*`, detailed in `docs/DISCOVERY_MODE.md`):**
  - `POST /discovery/toggle` (`{"enabled": bool}`), `GET /discovery/status`, `POST /discovery/run-now` (`{"topic"?: str}`), `GET /discovery/items` (`?status=&kind=&q=`), `PATCH|DELETE /discovery/items/<id>`, `GET|POST|DELETE /discovery/topics`, and `GET /discovery/runs`. All require JWT Bearer + active verified account (`gate_state == "active"`).

---

## 6. WhatsApp Endpoints (`/api/whatsapp/*`)

- `GET /api/whatsapp/status` (gate-exempt): returns `whatsapp_enabled`, `is_owner`, `is_admin`, `verify_mode` (`"inbound"|"outbound"`), `gate_state`, `bridge` (admin sees QR/pairing state; non-admins see public link info), `links` (user's verified personal number masked), `session`, `contacts_count`, `inbox_summary`, `pending_code`.
- **Personal Number Linking (All Users):**
  - `POST /api/whatsapp/link/start` (`{"phone": str}`) -> returns `link_code` (`AIVA-XXXXXX`, 10m TTL), `wa_me_url`, `verify_mode`, `instructions`.
  - `POST /api/whatsapp/link/verify-outbound` (`{"code": str}`) -> validates outbound code, updates `gate_state` (`active` or `credential_pending`).
  - `POST /api/whatsapp/link/unlink` (`{"phone"?: str}`), `POST /api/whatsapp/session/end`, `POST /api/whatsapp/test`.
- **Contacts & Inbox:**
  - `GET|POST /api/whatsapp/contacts`, `PUT|DELETE /api/whatsapp/contacts/<id>`.
  - `GET /api/whatsapp/inbox/summary`, `GET /api/whatsapp/messages` (`?q=&contact=&unread_only=&limit=&hours_back=`), `POST /api/whatsapp/messages/read`.
- **Admin Bridge Pairing:** `POST /api/whatsapp/pair/start` (`mode: "qr"|"code"`), `/pair/cancel`, `/pair/logout` (`403` for non-admin users).

---

## 7. Backend Support Matrix for Native Sidebar Sections

| Sidebar Section | Backend Status | Notes for Native App |
| --- | --- | --- |
| **Home** | **Supported** | Uses `/api/chat`, `/api/chat/stream`, `/api/voice/transcribe`, `/api/devices`, and `/api/history`. |
| **Chat** | **Supported** | Full SSE streaming chat, Edge TTS audio playback, Whisper dictation, wake-word, feedback, and history (`/api/history`). |
| **Devices** | **Supported** | Real `/api/devices` (with rename/revoke), `/api/auth/me`, `/api/devices/audit-logs`, and live `/ws/device` status. |
| **Discovery** | **Supported** | Wired to `/discovery/status`, `/discovery/toggle`, `/discovery/run-now`, `/discovery/items`, `/discovery/topics`, `/discovery/runs` (`DiscoveryView.xaml` + `AivaApiClient.Discovery.cs`). |
| **Memory** *(also reachable via Settings / Home)* | **Supported** | `/api/memory`, `/api/reminders`, `/api/memory/settings`, `/api/memory/export`, `/api/memory/forget-all`. |
| **Settings** | **Supported** | `/api/settings`, `/api/memory/settings`, `/api/whatsapp/*` personal number linking & contacts, local tray/startup/permissions, and Help/Updates (`/api/releases/latest`). |
| **Projects** | **Unsupported (No HTTP routes)** | Build clean honest **"Coming soon"** empty state (no fake projects or fabricated numbers). |
| **Automation** | **Unsupported (No HTTP routes)** | `WorkflowEngine`/`WorkflowService` are internal Python services without `/api/workflows*` routes. Build clean honest **"Coming soon"** empty state (optionally linking to chat-created Reminders/Routines via `/api/reminders`). |
| **Tools** | **Unsupported (No HTTP routes)** | Built-in agent tools have no `/api/tools*` catalog endpoint (only `top_tools` in `/api/telemetry`). Build clean honest **"Coming soon"** empty state. |
| **Help** | **Local + Releases API** | Build native Help / About / Shortcuts / Release-Notes view wired to real `/api/releases/latest` update check & local command reference (no fake support tickets). |
