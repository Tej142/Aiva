# Phase 0 Audit — AIVA Android App & Phone-to-PC Connectivity

**Branch:** `android-connectivity`  
**Date:** 2026-12-05  
**Scope:** Backend (`aiva_server.py`, `services/`, `core/`), Native Windows Client (`windows-app/`), Download Site (`site/`), and Documentation Verification.

---

## 1. Documentation Verification Summary

Verified `README.md`, `docs/AIVA_SYSTEM_CONTEXT.md`, `docs/AGENT_ARCHITECTURE.md`, `docs/CURRENT_APP_STATUS.md`, `docs/DISCOVERY_MODE.md`, and `docs/NATIVE_PROTOCOL.md` against the codebase:
- **Verified Accurate:**
  - Headless Flask + `flask-sock` backend (`aiva_server.py`), SQLite WAL storage (`storage/aiva.db`), Brevo OTP auth (`services/auth_service.py`), JWT access/refresh with `token_version` and `gate_state`, Discovery Mode (`core/discovery/` + `deploy/searxng/`), and WhatsApp Baileys bridge (`services/whatsapp-bridge/`).
  - Windows app is native C# / `.NET 8` + WinUI 3 (`windows-app/src/Aiva.Desktop/Aiva.Desktop.csproj`) using NAudio, `System.Speech`, DPAPI (`DpapiTokenStore`), `DeviceWebSocketAgent`, `WindowsCommandExecutor`, `ThemeTokens.xaml`, and `PerMonitorV2` DPI awareness in `app.manifest`. (`windows-agent/` is retired legacy Electron.)
  - Download site (`site/styles.css`, `site/index.html`) uses the Japanese-minimal warm cream/rose palette (`#FBF3EE`, `#FFFBF8`, `#6E4F45`, `#3A2A25`, `#5B4A44`, `#EE8472`/`#E97462`, `Outfit` & `Inter` fonts) and has an inactive Android placeholder button (`#hero-android-btn`).
  - Baseline tests pass: `40/40` `Aiva.Core.Tests` and `17/17` (`tests/test_discovery_mode.py` + `tests/test_websocket_e2e.py`).
- **Doc-to-Code Drift Noted:**
  - `docs/AGENT_ARCHITECTURE.md` / `README.md` still cite `TieredRouter (<10 ms, RULE_COUNT = 9)` as primary, whereas `core/agent/router.py` actually runs `SmartModelRouter` (fast LLM JSON classifier) whenever `LLMGateway` is active, keeping `TieredRouter` only for legacy test doubles.
  - `services/whatsapp-bridge/index.js` `/send` currently supports text-only `{ to, text }` (`sock.sendMessage(toJid, { text })`); image/media upload support must be added to fulfill chained `"screenshot my laptop and send it on WhatsApp"`.

---

## 2. What Exists & Will Be Reused

### Backend (`aiva_server.py`, `services/`, `core/`)
- **Auth & OTP (`services/auth_service.py`):** Brevo transactional email 6-digit OTP (`/api/auth/register`, `/api/auth/login`, `/api/auth/verify-otp`, `/api/auth/refresh`, `/api/auth/logout`, `/api/auth/me`), rate-limiting (3/10min per email, 10/10min per IP), `hmac`/constant-time compare, HS256 JWT access tokens + hashed refresh tokens, `token_version` revocation, and `_enforce_verification_gate`. **Reuse as-is** and extend for per-device tokens & new-device approval.
- **Database (`services/database_service.py`):** Thread-safe SQLite WAL manager with `users`, `otps`, `refresh_tokens`, `devices`, `command_audit_logs`, `user_settings`, WhatsApp tables, `MemoryStore`, and `DiscoveryStore`. **Reuse & migrate non-destructively.**
- **Agent Core (`core/agent/`):** `SmartModelRouter` + `AgentOrchestrator` + `ToolRegistry` + `policy.py` + `LLMGateway` + `MemoryEngine` + `DiscoveryRetriever`. **Reuse**, injecting live online user devices and their advertised tool schemas into tool routing/execution.
- **Discovery APIs (`/discovery/*`, `/api/discovery/*`):** All endpoints and 4 tools (`discovery_set`, `discovery_status`, `discovery_run_now`, `discovery_search_notes`) are intact. **Preserve untouched.**
- **Chat & Voice APIs:** `/api/chat`, `/api/chat/stream` (SSE `status`, `tool`, `delta`, `audio_chunk`, `final`), `/api/history`, `/api/voice/transcribe`, `/api/voice/tts`, `/api/memory`, `/api/reminders`, `/api/settings`, `/ws/hud`. **Reuse** and enrich with structured `artifacts[]` and live device/tool progress.

### Windows App (`windows-app/`)
- **DPAPI & Config (`DpapiTokenStore.cs`, `ConfigStore.cs`, `AppConfig.cs`):** DPAPI `CurrentUser` encryption (`tokens.dpapi`) and `AppConfig` URL normalization (`https://aivaserve.duckdns.org` default). **Reuse.**
- **Tray, Hotkey & Startup (`NativeTrayService.cs`, `StartupRegistrationService.cs`, `App.xaml.cs`):** Win32 tray icon, `Ctrl+Space` PTT, `--background` startup flag, HKCU Run key. **Reuse & wire Pause/Status cleanly.**
- **WebSocket & Executor (`DeviceWebSocketAgent.cs`, `WindowsCommandExecutor.cs`, `PermissionsStore.cs`, `CommandValidator.cs`):** Reconnecting WS client with backoff (`1s..30s`) and permission checks. **Reuse architecture & upgrade protocol/tools.**
- **Theme (`ThemeTokens.xaml`):** Light Cream/Rose + Dark Plum-Charcoal tokens and `PerMonitorV2` manifest. **Reuse.**

### Website CSS Tokens (`site/styles.css`)
Reuse exact tokens for Android Material 3 theme:
- `--bg-page: #FBF3EE`, `--bg-page-alt: #F6ECE6`, `--bg-card: #FFFBF8`, `--bg-subtle: #F2E5DD`, `--bg-code: #F4EAE3`
- `--accent-brown: #6E4F45`, `--accent-brown-hover: #573D35`, `--accent-brown-active: #47302A`, `--accent-text: #FFFBF8`
- `--sun-top: #E97462`, `--sun-bottom: #F5B4A3`, `--torii-red: #C85A4B`
- `--text-primary: #33241F` (desktop `#3A2A25`), `--text-secondary: #4E3E38` (`#5B4A44`), `--text-muted: #5C4B44` (`#7A6A64`)
- `--border-subtle: #EAE0DA`, `--border-card: #E5D7CF`, `--line: #DFCBC3`
- Typography: `Outfit` (light display) + `Inter` (body/UI).

---

## 3. What Must Change / Be Built

### Phase 1 — Backend Device Registry, Agnostic Envelope Protocol, Tool Registry & Artifacts
1. **Schema Migration (`devices`, `device_approvals`, `artifacts`, `command_audit_logs`):**
   - Extend `devices` with `capabilities_json` (advertised tool schemas) and `state_json` (`{locked, battery, paused, ...}`).
   - Add `artifacts` table (owner `user_id`, `device_id`, `mime_type`, `file_path`, `size_bytes`, `expires_at`, 24h auto-purge).
   - Extend `command_audit_logs` with `from_device`, `to_device`, `tool`, `error_code`, `nonce`.
   - Add device approval & per-device token support (`device_id` bound in JWT claims / per-device refresh tokens, new device approval via existing device or email OTP).
2. **Device-Agnostic Command Envelope & WS Protocol (`/ws/device`):**
   - Envelope: `{id, user_id, from_device, to_device, tool, params, issued_at, expires_at, nonce, requires_confirmation}` (server overwrites/validates `user_id` from verified auth, never trusts client `user_id`).
   - Reply: `{id, status: "ok"|"error"|"denied"|"timeout"|"offline", result, error_code, artifacts[]}`.
   - Heartbeat every **15 s**; staleness reaper marks devices **offline after 30 s** without heartbeat.
   - No offline queue in v1: return `offline` immediately with `last_seen` (while keeping backward compatibility if needed, defaulting to immediate `offline`).
   - Timeout defaults (configurable in `.env`): lock 10 s, screenshot 20 s, default 20 s; one retry on transient socket drop; idempotent dedup by `id` + replay protection via `nonce` + `expires_at`.
   - Direct tool execution endpoint (`POST /api/devices/<id>/execute`) for quick-action buttons without invoking LLM, plus dangerous-tool confirmation enforcement.
3. **Live Tool Registry Integration & Artifact Storage:**
   - Devices advertise JSON schemas (`name`, `description`, `params`, `danger_level`) on WS connect (`capabilities` / `register_tools`).
   - Agent Core brain (`SmartModelRouter` / `AgentOrchestrator`) sees user's live online devices + advertised tools (plus cloud tools like `discovery_*` and `whatsapp_*`) and routes naturally by tool-calling.
   - Short-lived HMAC-signed artifact upload/download URLs (`POST /api/artifacts/upload-url`, `PUT /api/artifacts/<id>/upload`, `GET /api/artifacts/<id>`) with strict `user_id` ownership check, size limits, compression, and 24 h expiry cleanup.
   - Extend `whatsapp_send` + `services/whatsapp-bridge/index.js` `/send` to support sending image/file artifacts (`image_base64` / `artifact_id`).
   - Document Caddy/Let's Encrypt TLS (`wss://` / `https://`) setup and `.env` configurables.

### Phase 2 — Windows Connectivity, Core Tools, Lock & Screenshot Pipeline
1. Connect with the new envelope + tool-schema advertisement + 15 s heartbeat carrying `state_json {locked, battery, paused}`.
2. Track lock state via `SystemEvents.SessionSwitch` + `OpenInputDesktop`; return `error_code: "PC_LOCKED"` on screenshot/input tools when locked.
3. Upgrade `take_screenshot` + `list_monitors`: WGC/DXGI Desktop Duplication with GDI fallback, `monitor` param (`primary` or `all` stitched), blank/DRM uniform-frame detection, resize to ~1920 px wide, JPEG/WebP compression, and upload via signed artifact URL.
4. Core tools: `lock_screen`, `take_screenshot`, `list_monitors`, `sleep`, `shutdown`, `restart` (warn contact loss & offer restart; require confirmation), `set_volume`, `set_brightness`, `open_app`, `open_url`, `get_system_status`, `list_files`, `send_file` (signed artifact upload), `get_clipboard`, `set_clipboard`, `show_notification`.
5. Safety: always-visible `"AIVA is controlling this PC"` indicator when executing remote actions, tray Pause toggle blocking remote control, per-step action log, `asInvoker` manifest (detect UAC/elevation needs and return clear PC-approval message).

### Phase 3 — Windows Control Ladder
1. **Ladder Tier 1:** Direct tools (`open_app` with dynamic Start Menu `.lnk` + `Get-StartApps` / `shell:AppsFolder\<AUMID>` index, `open_url`, shortcuts, media keys).
2. **Ladder Tier 2:** UI Automation via **FlaUI** (`FlaUI.UIA3`) — find controls by `Name`/`AutomationId` and invoke, plus `list_windows` and `focus_window`.
3. **Ladder Tier 3:** Vision fallback — screenshot -> coordinate prediction -> `SendInput` (with Per-Monitor V2 DPI mapping) -> screenshot verify (max 10 steps).
4. **Browser:** **Playwright for .NET** (`Microsoft.Playwright`) using dedicated AIVA `user-data-dir` + remote debugging (never touches default Chrome/Edge profile).

### Phase 4 & 5 — Android App (Kotlin + Jetpack Compose + Material 3)
- New `android-app/` Gradle project (minSdk 26, Kotlin, Jetpack Compose, Material 3, MVVM, Hilt, OkHttp WS + Retrofit, Room, Coroutines/Flow, Android Keystore `EncryptedSharedPreferences`, `wss://` in release, dev-only `network_security_config.xml` in `debug`).
- Pluggable `ToolExecutor` interface (`register`, `execute`) for future phone-as-target phase (advertising `[]` in v1).
- Screens: Splash, Register/Login (Email + OTP + new-device approval), Home, Chat (text, voice, inline zoomable/saveable images, live tool-progress chips), Devices (PC card, status/lock/battery/last_seen, quick actions, rename/revoke, dangerous-tool confirmation), Automation, Tools, Projects, Settings, Discovery (toggle, status, Pending/Approved/Topics).
- Voice: tap-to-talk + hands-free, live transcript, streamed replies, TTS spoken replies, barge-in, animated flat AIVA logo states (listening/thinking/speaking).
- Exact Cream/Rose Japanese theme from `site/styles.css`.

### Phase 6 & 7 — Security Hardening & Verification
- Per-device JWT access + refresh, new-device approval flow, rate limiting, audit log, cross-user isolation, instant revoke disconnect.
- Windows unit tests (lock-state, blank-image detection, DPI coordinate mapping, tool schemas) + Backend/E2E test suite (registration, routing, lock, screenshot round trip, `PC_LOCKED`, offline target, timeout, cross-user isolation, revoked device, reconnect, dangerous-tool confirmation, PC->phone `TOOL_NOT_AVAILABLE`).
