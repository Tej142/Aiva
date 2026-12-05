# AIVA System & Application Status Report

**Report Date:** December 5, 2026  
**Environment:** Cloud Server + Dockerized Loopback SearXNG + Native Windows Desktop App (`windows-app/`, `AIVA 2.0`) + Public Download Site (`site/`)  
**Cloud Domain:** `https://aivaserve.duckdns.org` (Oracle Cloud VM `140.245.254.83:5000`)  
**Repository Branch:** `origin/main`  

---

## 1. Executive Summary

AIVA now runs `AIVA 2.0` on a unified Japanese-minimal design system across its public download portal and native Windows desktop client, backed by autonomous Discovery Mode research on Oracle Cloud:
1. **Public Download Website (`site/`)**: Warm cream/rose landing page at `https://aivaserve.duckdns.org/` featuring a 3-layer Fuji panorama hero, self-hosted `Outfit` & `Inter` typography, live Windows release resolution (`/api/releases/latest` -> `AIVA 2.0`), and an honest inactive Android placeholder.
2. **Native Windows Desktop App (`windows-app/`, Version `2.0`)**: Native C# / `.NET 8` **WinUI 3** (`Windows App SDK 1.6`, `CommunityToolkit.Mvvm`) client packaged into [AIVA-Setup.exe](file:///d:/aiva/windows-app/dist/AIVA-Setup.exe) via Inno Setup 6 (`46,773,019` bytes / `44.6 MB`, SHA-256 `ef91e70119cac43c1427cbef17a6af3336fff9ed8e5c162137b03248916bfaf4`). Features split-aligned user/assistant chat bubbles (`ChatView`), clean tool metadata chips without raw JSON braces, and the dedicated **Discovery** workspace (`DiscoveryView`). Replaces the legacy Electron `windows-agent/` wrapper.
3. **Discovery Mode (`core/discovery/` + `deploy/searxng/`)**: Active on Oracle Cloud (`aiva-searxng` Docker container bound to `127.0.0.1:8888`, `trafilatura 2.4.0`, `feedparser 6.0.14`, daily quotas configured in `.env`). Live cloud DB verified with `17` completed runs, `249` saved items (`162` approved, `87` pending), and explicit `discovery_search_notes` tool execution (`5.4 ms`). *(Follow-up optimization identified: `DiscoveryRetriever._vector_rerank` currently makes a remote embedding call that exceeds the `50 ms` prompt-injection cap and skips auto-injection.)*
4. **Design System (`ThemeTokens.xaml`)**: Default **Light** cream/rose theme (`#FBF3EE`, `#FFF9F5`, `#6E4F45`, `#EE8472`, `#3A2A25`) and optional **Dark** warm plum-charcoal theme (`#17141C`, `#211D28`, `#C98C78`, `#EE8472`, `#F6ECE7`) with WinUI accent overrides (zero cyan/blue leakage), centered `MaxWidth="880"` layout (`MaxWidth="1040"` in Discovery), and crisp stadium capsules (`Height="56"`, `CornerRadius="28"`).
5. **Verification**: `16/16` `tests/test_discovery_mode.py` passing locally and on Oracle VM; `40/40` `Aiva.Core.Tests` passing during the `AIVA 2.0` release build (`build-release.ps1 -Version "2.0"`).

---

## 2. Cloud Server Infrastructure (Oracle Cloud VM)

| Metric / Parameter | Value / Status | Verification Method |
|---|---|---|
| **Public Host IP** | `140.245.254.83` | Direct SSH & HTTP probing |
| **Server Port** | `5000` (HTTP & WSS) | Live service listener |
| **Operating System** | Oracle Linux Server 9.8 (`x86_64`) | `cat /etc/os-release` |
| **Runtime Services** | `aiva.service`, `aiva-whatsapp.service`, `docker.service` (`aiva-searxng`) | `systemctl is-active` -> all `active` |
| **SearXNG Loopback** | `127.0.0.1:8888->8080/tcp` (non-public loopback only) | `docker ps` / `ss -tlnp` |
| **Installer Hosting** | `/downloads/AIVA-Setup.exe` & `/download/windows-agent` (`44.6 MB`, v`2.0`) | HTTP 200 + SHA-256 verified |
| **Health & Gate** | `/health` `200 OK`, `/discovery/status` unauthenticated `401` | Live HTTPS checks |

### Live Healthcheck Response
```json
GET http://140.245.254.83:5000/health
HTTP/1.1 200 OK
{
  "status": "healthy",
  "kernel_active": true,
  "devices_online": 0
}
```

---

## 3. Subsystem Breakdown & Status

### A. Authentication & Email OTP (`services/auth_service.py`)
- **Status:** **Operational & Verified Live**
- **Email Service Provider:** Brevo Transactional Email API (`POST https://api.brevo.com/v3/smtp/email`)
- **Sender Account:** `charanpc1420091@gmail.com`
- **Security:**
  - 6-digit cryptographically secure OTP with a 10-minute expiry window.
  - Rate limiting enforced (maximum 5 requests per 10-minute window per IP/email).
  - Max 5 failed OTP attempts before invalidation.
  - Constant-time secret comparison (`hmac.compare_digest`).
  - Passwords avoided in favor of passwordless email OTP; HMAC-SHA256 JWT access tokens (15m expiry) and cryptographically random refresh tokens (30d expiry).
  - Registration stores user full name and tracks `onboarded` state.

### B. Multi-Tenant Data Isolation (`services/database_service.py`, `kernel.py`)
- **Status:** **Operational & 100% Isolated**
- **Database Schema:** SQLite at `storage/aiva.db` with WAL mode and `busy_timeout = 5000`.
- **User Scoping:**
  - `user_memories (id, user_id, fact_key, fact_value, category, updated_at)`
  - `conversation_history (id, user_id, role, content, created_at)`
  - `user_task_patterns (id, user_id, trigger_pattern, goal_template, ...)`
  - `user_settings (user_id, setting_key, setting_value, updated_at)`
- **Security Guarantee:**
  - All endpoints derive `user_id` strictly from verified JWT tokens via `@require_auth`.
  - Client-supplied `user_id` parameters are ignored.
  - Kernel sets active user context (`kernel.set_active_user(user_id)`) per request.
  - Automatic migration script preserved all pre-existing data under Charan's account (`charanpc1420091@gmail.com`).
  - Verified by dedicated multi-user isolation test suite (`tests/test_data_isolation.py`).

### C. Device Registry & Real-Time Command Channel (`services/device_channel.py`)
- **Status:** **Operational**
- **Protocol:** Outbound WebSocket (`ws://` / `wss://` at `/ws/device`), device sends authenticated handshake with `device_token`.
- **Heartbeat:** Ping/pong every 30s with 10s timeout.
- **Routing:** AIVA actions route to target device by name or default to the most recently active online device. Clear, human-friendly error messages if no device is online.

### D. Native Windows Desktop App (`windows-app/` — `AIVA 2.0`)
- **Status:** **Built, Verified & Published (`AIVA-Setup.exe`, `44.6 MB`, SHA-256 `ef91e70119cac43c1427cbef17a6af3336fff9ed8e5c162137b03248916bfaf4`)**
- **Technology:** C# / `.NET 8`, WinUI 3 (`Windows App SDK 1.6`), `CommunityToolkit.Mvvm`, NAudio, Windows SAPI (`System.Speech`), DPAPI encryption.
- **UI Architecture:**
  - Custom extended titlebar with notification bell + unread indicator, Light/Dark manual toggle, fullscreen toggle, and collapsible navigation sidebar (`< 1040px`).
  - Centered `MaxWidth="880"` views (`Home`, `Chat` with right-aligned user bubbles and left-aligned AIVA bubbles, `Devices`, `Settings`, `Help`, `Login`), `MaxWidth="1040"` `Discovery` view, and honest `Coming soon` cards (`Projects`, `Automation`, `Tools`).
  - Passwordless 6-digit email OTP auth flow (`LoginView`), voice PTT (`Ctrl+Space`) + offline `"Hey AIVA"` wake word, and system tray persistence (`--background`).
  - Packaged with Inno Setup 6 via `windows-app/build-release.ps1 -Version "2.0"` -> `windows-app/dist/AIVA-Setup.exe`.

### E. Discovery Mode (`core/discovery/` + SearXNG)
- **Status:** **Deployed Live on Oracle Cloud VM (with one automatic-retrieval timing optimization pending)**
- **Live Metrics (User `0bc3e6b0`):** `17` completed runs, `249` notes saved (`162` approved, `87` pending), `5` items verified active via `discovery_search_notes` (`5.4 ms`).
- **Pending Tune:** `DiscoveryRetriever._vector_rerank` currently invokes `get_embedding_sync` synchronously inside the `50 ms` retrieval budget when the query embedding is uncached, exceeding `50 ms` (`~94–97 ms`) and skipping automatic `<reference_notes>` prompt injection. Updating `_vector_rerank` to cache-only lookup + FTS5 fallback keeps latency at `3–13 ms`.

### F. Japanese-Minimal Design System (`ThemeTokens.xaml` + `site/styles.css`)
- **Status:** **Deployed on Download Site & Native Desktop Client**
- **Light Theme (Default):** `#FBF3EE` warm cream base, `#FFF9F5` cards, `#6E4F45` brown accent, `#EE8472` sun coral, `#3A2A25` / `#5B4A44` ink.
- **Dark Theme (Optional):** `#17141C` deep plum-charcoal base, `#211D28` cards, `#C98C78` rose-brown accent, `#EE8472` sun coral, `#F6ECE7` / `#CBB9B2` ink (zero cyan/indigo/navy anywhere).
- **Typography:** Self-hosted `Outfit` & `Inter` fonts in `site/fonts/` and `windows-app/src/Aiva.Desktop/Assets/Fonts/` (zero external CDN calls).

---

## 4. Verification Summary

- **`tests/test_discovery_mode.py`:** **`16 / 16` passed** locally (`4.35s`, 2026-12-05) and **`16 / 16` passed** on Oracle VM (2026-12-04), covering schema/FTS5, per-user isolation, SSRF & `robots.txt` guards, 6 search adapters, safety/quality gates, idle worker/quotas, `< 50 ms` / `<= 600` token retrieval contract, 4 agent tools, and `--dry-run`.
- **`windows-app/tests/Aiva.Core.Tests`:** **`40 / 40` passed** (`361 ms`) during the `AIVA 2.0` release build (`build-release.ps1 -Version "2.0"`), including `DiscoveryProtocolTests`.
- *(Historical baseline `2026-12-03`: `7/7` `tests/test_download_site.py`, `15/15` early isolation/device/auth regression tests, and `56` WinUI desktop Light/Dark screenshots audited.)*

---

## 5. Deployment & Release Information

- **Public Download Site:** `https://aivaserve.duckdns.org/`
- **Windows App Download Endpoint:** `https://aivaserve.duckdns.org/downloads/AIVA-Setup.exe` (and `/download/windows-agent`, resolved via `storage/downloads/latest.json`)
- **Release Publishing Command:** `python scripts/release.py --platform windows --file windows-app/dist/AIVA-Setup.exe --version 2.0 --filename AIVA-Setup.exe`
- **GitHub Repository:** `https://github.com/Tej142/Aiva.git`
