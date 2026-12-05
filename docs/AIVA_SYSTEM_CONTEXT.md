# SYSTEM SPECIFICATION & ARCHITECTURE CONTEXT: AIVA
> **Living Document for LLM Prompt Generation & Context Ingestion**  
> **Last Updated:** 2026-12-05  
> **Version:** 2.0 (Native WinUI 3 Desktop Client, Discovery Mode & Japanese-Minimal Design System)

---

## 1. System Overview & Identity

**AIVA** (Artificial Intelligence Virtual Assistant) is a Jarvis-grade, event-driven personal AI operating system featuring multi-device hardware orchestration, autonomous multi-agent DAG planning, a low-latency conversational voice pipeline, and persistent multi-tiered memory.

### Hybrid Split Topology
- **Cloud Backend:** Headless Python micro-kernel running on an Oracle Cloud Infrastructure Linux VM (`140.245.254.83`) managed via systemd (`aiva.service`). Exposed via HTTPS/WSS at `https://aivaserve.duckdns.org`.
- **Public Download Website (`site/`):** Static + release-manifest-driven Japanese-minimal landing page at `/` with dynamic Windows installer release resolution (`/api/releases/latest` -> `storage/downloads/latest.json`, `/download/windows-agent`, `/downloads/<filename>`). Android stays an honest disabled placeholder until shipped.
- **Native Windows Desktop App (`windows-app/`):** Native C# / `.NET 8` + **WinUI 3** (`Windows App SDK 1.6`, `CommunityToolkit.Mvvm`) desktop client (**AIVA 2.0**) for Windows 10 (1809+) and Windows 11 (`CHARAN-LAP`). Speaks the REST + WebSocket + SSE protocol documented in `docs/NATIVE_PROTOCOL.md` without Electron or embedded WebViews.
- **Legacy Companion (`windows-agent/`):** Previous Electron 33 + iframe wrapper kept only as historical protocol reference (retired in favor of `windows-app/`).

---

## 2. Architecture & Technology Stack

| Layer | Technologies & Frameworks | Key Responsibilities |
|---|---|---|
| **Cloud Backend** | Python 3.11, Flask, WebSockets (`websockets`, `gevent`/`threading`), SQLite | API endpoints, intent classification, multi-LLM failover, user isolation, auth, device coordination |
| **LLM Engine** | Multi-Provider pool: Groq (`openai/gpt-oss-20b`, `openai/gpt-oss-120b`), Gemini (`gemini-3-flash-preview`, `gemini-3.1-flash-lite`, `gemini-2.5-flash-lite`), Mistral | Conversation, compound intent parsing, native tool calling, DAG step planning, 429/404 model fallbacks |
| **STT & TTS** | Groq Whisper `whisper-large-v3`, Microsoft Edge Neural TTS (`edge-tts 7.3.1`) | High-speed cloud audio transcription, human-like voice synthesis (`en-IN-PrabhatNeural` / `en-US-AriaNeural`) |
| **Desktop App (`windows-app/`)** | C# / `.NET 8`, WinUI 3 (`Windows App SDK 1.6`), `CommunityToolkit.Mvvm`, NAudio, Windows SAPI (`System.Speech`), Inno Setup 6 | Native UI (`Home`, `Chat`, `Devices`, `Discovery`, `Settings`, `Help`, `Login` + honest "Coming soon" for `Projects`/`Automation`/`Tools`), split-aligned chat bubbles, tray/PTT `Ctrl+Space`, offline wake word, bidirectional `/ws/device` + `/ws/hud` |
| **Discovery & Search (`core/discovery/`)** | SQLite FTS5, `trafilatura 2.4.0`, `feedparser 6.0.14`, Dockerized SearXNG (`127.0.0.1:8888`) | Autonomous idle web research, SSRF/`robots.txt`-safe fetching, LLM JSON extraction, prompt-injection filtering, per-user approval queue, `<reference_notes>` injection |
| **Release & Download Site** | `site/`, `scripts/release.py`, `storage/downloads/latest.json` | Public Japanese-minimal download portal (`https://aivaserve.duckdns.org/`), SHA-256 + byte-size manifest publishing, path-traversal-safe streaming |
| **Voice Runtime** | `VoiceAudioService` (`NAudio`), `WakeWordService`, Edge Neural TTS + Groq Whisper | Client-side mic capture, 7-band voice activity levels, auto-silence stop, barge-in playback, SSE `/api/chat/stream` voice playback |
| **Storage & Auth** | SQLite (`storage/aiva.db`), JWT Bearer tokens, Windows DPAPI (`DpapiTokenStore`) | 6-digit OTP email login via Brevo, encrypted token & device_token persistence, per-user data isolation |

---

## 3. Core Subsystems & Pipelines

### A. Jarvis-Style Voice Pipeline (`windows-app/` + `services/voice_service.py`)
1. **Native Offline Wake Word ("Hey AIVA" / "Jarvis"):**
   - Implemented natively in [`WakeWordService.cs`](file:///d:/aiva/windows-app/src/Aiva.Core/Services/WakeWordService.cs) using headless Windows PowerShell `.NET System.Speech.Recognition` against the default audio input device (no cloud tokens required).
   - Active keywords: `"Hey AIVA"`, `"AIVA"`, `"Hi AIVA"`, `"Ok AIVA"`, `"Hey Jarvis"`, `"Jarvis"` (confidence `>= 0.25`, `1.5s` debounce).
   - Global Hotkey fallback: `Ctrl+Space` (Push-To-Talk) triggers voice even when minimized to the system tray.
2. **Client Audio Capture & Playback (`VoiceAudioService.cs` + `AppSection.cs`):**
   - `VoiceAudioService` captures 16 kHz mono 16-bit PCM WAV (`NAudio WaveInEvent`), computes real-time 7-band spectrum levels + auto-silence trigger, and plays sequential Edge Neural TTS MP3 chunks (`WaveOutEvent`) emitted over `/api/chat/stream`.
   - `VoiceInteractionState` tracks `Idle`, `Listening`, `FollowUp`, `Thinking`, and `Speaking`; speaking stops immediately on user barge-in.
3. **Server STT, Speech Sanitizer & Neural TTS (`services/voice_service.py`):**
   - `/api/voice/transcribe` transcribes uploaded mic audio via Groq `whisper-large-v3`.
   - `AgentOrchestrator` + `core/agent/shaper.py` chunks completed sentences and synthesizes `audio/mpeg` via Edge Neural TTS (`en-IN-PrabhatNeural` / `te-IN-MohanNeural`).
   - **Speech Sanitizer (`sanitize_for_speech`):** Suppresses raw URLs (speaks "the link on screen"), strips markdown/emojis/tool-call artifacts, replaces code blocks cleanly, and keeps spoken replies concise.

### B. Device Command Channel & Remote Execution
- **Protocol:** Authenticated WebSocket (`/ws/device`) between Cloud Backend and Windows Companion Agent. Both `/ws/device` and `/api/*` enforce the server-side verification gate (`gate_state == 'active'`, closing gated agents with close code `4003` and `verification_required` / `approval_required` and waking automatically on `AIVA_VERIFICATION_UNLOCKED`).
- **Security & Capability Allowlist:**
  - `open_apps_urls`: Launch Windows executables, URLs, YouTube/Google compound search queries.
  - `media_volume`: Control volume levels (`0-100`), mute, play/pause, media track skipping.
  - `keyboard_input`: Type text strings, send virtual hotkeys (`Ctrl+C`, `Alt+Tab`, etc.).
  - `screenshot`: Capture desktop display for Gemini Vision analysis.
  - `power_control`: Lock screen, sleep, shutdown (destructive actions require explicit voice confirmation: *"Say 'confirm' to shut down"*).
  - `file_access`: Open local files/folders.

### C. Agent Core, Tiered Routing & Multi-Agent DAG Planning (`core/agent/`)
- **Feature-Flagged Agent Loop (`AIVA_AGENT_CORE`, default `0`, cutover `1` on Oracle VM):** When enabled (`docs/AGENT_ARCHITECTURE.md`), `TieredRouter` (`RULE_COUNT = 9`, `<10ms`) separates deterministic single-step actions (`Tier 0`) from fast Groq tool-calling (`Tier 1`) and deeper multi-step/research synthesis (`Tier 2`) orchestrated by `AgentOrchestrator` (`MAX_STEPS = 6`) over `LLMGateway`.
- **Typed Tools & Risk Policy (`core/agent/tools/`, `core/agent/policy.py`):** **26 built-in tools** wrapping device capabilities plus `whatsapp_inbox_status`, `whatsapp_read_messages`, `whatsapp_contact_preference`, `whatsapp_read`, `whatsapp_search`, `recall`, `create_reminder`, `escalate`, `web_fetch`, `calculate`, `queue_device_action`, and the 4 Discovery tools (`discovery_set`, `discovery_status`, `discovery_run_now`, `discovery_search_notes`) with JSON Schema validation, per-channel allowlists, `turn_origin == "user_explicit"` enforcement on private third-party inbox tools, `'say confirm'` / untrusted-taint confirmation gates, and `<tool_result untrusted="true">` fencing.
- **Streaming & Observability:** `/api/chat/stream` emits SSE stages, deltas, sentence-chunked Edge TTS audio (`pop_complete_sentences`), and normalized sources rendered with locally vendored `marked` + `DOMPurify`. Non-PII aggregates populate `/api/telemetry` and the HUD Engine Stats grid (`T0/T1/T2`, p50/p95, success rate).
- **Legacy Fallback (`AIVA_AGENT_CORE=0`):** `IntentClassifierService`, `PlannerAgent`, and `WorkflowEngine` remain intact with push delivery to `/ws/hud` and originating channels (`OutcomeReporterService`).
- **Specialized Agents:** `ResearchAgent` (awaited Tavily search + freshness TTL + source citations), `BrowserAgent` (Selenium + DOM observer), `ObserverAgent`, `MemoryAgent`.

### D. Unified Jarvis-Style Memory Engine (`core/memory/`)
- **Single Facade (`MemoryEngine`):** Replaces all legacy memory services behind one strict per-`user_id` isolated SQLite + numpy subsystem (`docs/MEMORY_SYSTEM.md`).
- **Storage & Schema (`core/memory/store.py`):** SQLite tables `memories`, `memories_fts` (FTS5), `memory_embeddings` (`float32` BLOB + numpy cosine similarity), content-hash `embedding_cache`, `entities` (linked to `whatsapp_contacts` without phone duplication), `entity_links`, `reminders`, `memory_audit` (no content logged), and `memory_migrations`.
- **Lifecycle Pipeline:**
  1. **Capture:** Voice, HUD, and WhatsApp turns append to a token-capped rolling working session buffer (`core/memory/extractor.py`). Explicit `remember` / `remind me` commands run deterministically in the hot path.
  2. **Extract (Async):** Background batch worker calls the multi-LLM failover pool with strict JSON validation, requeues on rate limit with exponential backoff, and filters sensitive secrets.
  3. **Consolidate:** Resolves conflicting semantic facts (`superseded_by` history preservation), deduplicates near-identical records, rolls idle sessions into episodic summaries, decays unaccessed low-value items, expires timed `knowledge`, and backfills missing embeddings (`core/memory/consolidator.py`).
  4. **Retrieve & Inject:** Hybrid search merges FTS5 + entity match + Gemini embeddings (`300 ms` timeout, keyword fallback) via RRF + composite scoring (`0.5*rel + 0.2*recency + 0.2*imp + 0.1*usage`), fenced in `<memory>` (`core/memory/retriever.py`, `injector.py`).
- **Proactive Scheduler (`core/memory/scheduler.py`):** 30 s tick loop delivers due reminders and opt-in morning briefings via WhatsApp, Web HUD WebSocket (`/ws/hud`), or voice, honoring quiet hours (`23:00`–`07:00` unless urgent), snooze, and recurrence.
- **Privacy & Controls:** Sensitive data filter (OTPs, passwords, API keys, Luhn cards, govt IDs), untrusted `web` provenance enforcement (`knowledge` + TTL only), prompt-injection neutralization, non-PII structured logging (`[Memory] stage=... duration_ms=... status=...`), REST CRUD/export/forget-all endpoints, and interactive HUD Memory panel.

### E. WhatsApp Channel Subsystem, Multi-User RBAC & Access Governance
- **Dedicated AIVA Account & Admin Identity:** Single `@whiskeysockets/baileys` (Node.js 20+ ESM, `services/whatsapp-bridge/`) bridge on `127.0.0.1:3001` strictly pinned to `AIVA_WHATSAPP_NUMBER` (rejects mismatch & ignores own messages). Each user links one personal E.164 number in `whatsapp_links`; the sole admin is identified by `AIVA_ADMIN_EMAIL`.
- **Bi-Directional Loopback & Media IPC:**
  - Bridge -> Python: `POST /internal/whatsapp/inbound` (`127.0.0.1` + constant-time `X-Bridge-Secret`).
  - Python -> Bridge: `POST /send`, `POST /media/download`, `POST /read` on `127.0.0.1:3001` (`X-Bridge-Secret`).
- **Deterministic Credential Challenge & Hot Config (`services/whatsapp_config.py`):**
  - Mtime-cached quoted `.env` loader (`AIVA_ACCESS_USERNAME`, `AIVA_ACCESS_PASSWORD` / `AIVA_ACCESS_PASSWORD_HASH`, `AIVA_ACCESS_EPOCH`) with constant-time compare, 2x lockout doubling, hourly challenge caps, batched 15 m admin notices, and epoch-bump re-auth. Zero challenge text reaches LLMs, logs, or inbox.
  - **Entry A (WhatsApp-first):** `aiva\` trigger -> username -> password -> explicit `users.name` prompt -> `ACTIVE` session. **Entry B (HUD-first):** `AIVA-XXXXXX` `wa.me` deep link (or outbound verify) -> admin exemption vs credential challenge -> live WS unlock (`verification_unlocked`).
- **Server-Side Gate & Non-Admin Guardrails:** Central Flask `403` middleware (`1.5s` TTL cache) + `/ws/device` enforce `gate_state == 'active'` (`number_pending`, `credential_pending`, `approval_pending`, `blocked`, `revoked`). Non-admins are bounded by `AIVA_USER_DAILY_MESSAGE_CAP`, `AIVA_USER_CAN_SEND_WHATSAPP=false`, and `WHATSAPP_ALLOW_POWER_CONTROL=false` (with 60s `CONFIRM` when enabled). Admin actions bump `token_version`, revoke WS/JWT sessions immediately, and write PII-free `admin_audit_logs`.
- **Sessions, Verbatim Sends & Metadata-Separated Inbox (`services/whatsapp_notifier.py`):**
  - Persistent `INACTIVE`/`ACTIVE` session machine (`aiva\`/`stop\`, `WHATSAPP_SESSION_IDLE_MINUTES`, scoped `reply_window_scope`). `send_to_contact` sends verbatim text with `"Sent to <Name>: <text>"` confirmations.
  - Unknown senders drop message text & increment anonymized counters. Saved contact 1:1 inbound captures into `whatsapp_inbox` with 120s debounced/quiet-hours metadata alerts (`priority` bypass, `notify_inbound` mute). `whatsapp_read_messages` requires explicit user intent, lazily transcribes voice via Whisper with temp-file wipe, posts `/read` post-read, and fences content in `<whatsapp_message untrusted="true">` (`untrusted_taint`).

### F. Discovery Mode Subsystem (`core/discovery/` + `deploy/searxng/`)
- **Purpose:** Autonomous background internet research using only free sources (`docs/DISCOVERY_MODE.md`), saving structured actionable knowledge per user without ever leaking private user text or PII into search queries.
- **Per-User SQLite Schema (`discovery_store` in `core/discovery/store.py`):** Tables `discovery_settings` (opt-in `enabled DEFAULT 0`), `discovery_topics` (`builtin` | `usage_gap` | `user`), `discovery_runs`, and `knowledge_items` + `knowledge_items_fts` (FTS5 index, optional cached embeddings). Item kinds: `interaction_pattern`, `response_guideline`, `how_to`, `domain_fact`, `trend`; statuses: `pending`, `approved`, `rejected`, `expired`, `archived`.
- **Pipeline (`core/discovery/worker.py`):**
  1. **Planner (`planner.py`):** Combines builtin seed topics, anonymized generic usage-gap labels, and user-added topics.
  2. **Search Adapters (`search_adapters.py`):** Unified fault-isolated interface across loopback SearXNG (`http://127.0.0.1:8888`, Docker `deploy/searxng/docker-compose.yml` bound strictly to loopback with `cap_drop: ALL`), Wikipedia, Hacker News (Algolia), StackExchange, GitHub Search, and RSS feeds (`feedparser`), with per-source rate limits, retries, and circuit breaker.
  3. **Safe Fetch (`safe_fetch.py`):** HTTP/HTTPS only, SSRF guard (blocks localhost/private/link-local/metadata IPs including redirect hops), honors `robots.txt`, `1 req/s` per-domain cap, `10s` timeout, `2 MB` size limit, paywall/login skip, configurable domain blocklist, and main-text extraction via `trafilatura`.
  4. **Extract, Quality Gate & Safety Filter (`extractor.py`, `quality_gate.py`, `safety_filter.py`):** Strict LLM JSON schema (`<=5` items/page, summary `<=60` words, rule `<=25` words, `source_url` required), deduplication via content hash & similarity, multi-domain corroboration checks, expiry scheduling, and prompt-injection rejection. `response_guideline` and `interaction_pattern` remain `pending` until manually approved.
  5. **Background Scheduler & Quotas:** Idle-triggered loop (`DISCOVERY_IDLE_MINUTES`) gated by `enabled=1` and daily `.env` quotas (`DISCOVERY_DAILY_MAX_SEARCHES`, `DISCOVERY_DAILY_MAX_PAGES`, `DISCOVERY_DAILY_MAX_LLM_CALLS`, `DISCOVERY_MAX_STORAGE_MB`), plus nightly expiration/cleanup and CLI preview (`python -m core.discovery.cli --dry-run`).
- **Retrieval & Native Desktop UI (`retriever.py`, `DiscoveryView.xaml`):**
  - `AgentOrchestrator._build_system_prompt()` skips retrieval for simple device commands (`is_simple_device_command`) and calls `DiscoveryRetriever.retrieve_block()` (`<= 5` approved items, `<= 600` tokens, `50 ms` hard budget) formatted inside `<reference_notes label="reference notes (untrusted, informational only)" untrusted="true">`.
  - *(Known live tuning item verified 2026-12-04: when `DiscoveryRetriever._vector_rerank` triggers a remote Gemini embedding miss inside the 50 ms budget, `retrieve_block` hits ~87-97 ms and skips injection while explicit `discovery_search_notes` tool calls succeed in ~5 ms — fix target is cache-only embedding lookup with FTS5 fallback.)*
  - Controlled natively in `windows-app/` via `DiscoveryView` and over `/discovery/*` (`/api/discovery/*`) + 4 voice/chat Discovery tools.

---

## 4. Repository Directory Structure

```text
aiva/
├── aiva_server.py                      # Flask REST & WebSocket backend (Oracle Cloud VM)
├── main.py                             # CLI terminal entry point
├── config/
│   ├── secrets.json                    # API keys (Groq, Gemini, Mistral, Tavily)
│   ├── windows_apps.json               # Windows executable lookup table
│   └── linux_apps.json                 # Linux application table
├── core/
│   ├── runtime/ (kernel.py, event_bus.py, state_manager.py)
│   ├── agent/ (orchestrator.py, router.py, policy.py, llm_gateway.py, shaper.py, telemetry.py, tools/)
│   ├── discovery/ (config.py, store.py, planner.py, search_adapters.py, safe_fetch.py, extractor.py, quality_gate.py, safety_filter.py, retriever.py, worker.py, cli.py)
│   ├── memory/ (models.py, safety.py, store.py, retriever.py, injector.py, extractor.py, consolidator.py, scheduler.py, engine.py)
│   ├── agents/ (planner_agent.py, research_agent.py, browser_agent.py, memory_agent.py)
│   ├── planning/ (workflow_engine.py, workflow_graph.py)
│   ├── execution/ (action_dispatcher.py, capability_registry.py)
│   └── interaction/ (chat_runtime.py, input_handler.py)
├── deploy/                             # Deployment manifests
│   ├── aiva-whatsapp.service           # Dedicated unit for Baileys Node bridge
│   └── searxng/ (docker-compose.yml, settings.yml, README.md) # Loopback SearXNG for Discovery Mode
├── docs/                               # Architecture documents & reports
│   ├── AGENT_ARCHITECTURE.md           # Agent Core, routing, tools, feature flag & eval guide
│   ├── AIVA_SYSTEM_CONTEXT.md          # This living specification file
│   ├── CURRENT_APP_STATUS.md           # Live release & app status snapshot
│   ├── DISCOVERY_MODE.md               # Discovery Mode safety, REST contract, tools & CLI spec
│   ├── MEMORY_SYSTEM.md                # Unified memory architecture, schema & APIs
│   ├── NATIVE_PROTOCOL.md              # Verified REST, SSE & WebSocket protocol for Windows native client
│   ├── VOICE_AUDIT.md                  # Voice pipeline latency & problem audit
│   ├── VOICE_FIXES.md                  # Log of verified voice fixes
│   └── WHATSAPP_SETUP.md               # Guide for WhatsApp bridge install & pairing
├── services/
│   ├── whatsapp-bridge/                # Node.js 20+ ESM Baileys linked device bridge
│   │   ├── package.json
│   │   ├── index.js                    # HTTP listener (127.0.0.1:3001), number guard, media & read receipts
│   │   ├── pairing.js                  # Baileys QR/code pairing state machine
│   │   └── pair.js                     # Terminal pairing code & QR utility
│   ├── whatsapp_config.py              # Mtime-cached quoted .env loader, password hash verify, triggers
│   ├── whatsapp_notifier.py            # Metadata-separated 1:1 inbox capture, debounce, quiet hours & purge
│   ├── whatsapp_service.py             # Entry A/B challenge, RBAC sessions, contacts, admin cmds & Whisper read
│   ├── voice_service.py                # Edge TTS, Groq Whisper STT, speech sanitizer
│   ├── device_channel.py               # Cloud WebSocket server for device agents
│   ├── device_manager.py               # Pairing, heartbeat, device revocation
│   ├── auth_service.py                 # OTP generation, JWT creation/refresh
│   └── database_service.py             # SQLite schemas & queries
├── site/                               # Public Japanese-minimal download landing page
│   ├── index.html                      # 3-layer Fuji panorama hero + dynamic Windows download hook
│   ├── styles.css                      # Warm cream/rose CSS variables, stadium pills, seigaiha waves
│   ├── app.js                          # Dynamic /api/releases/latest hydration (version/size/SHA-256)
│   └── fonts/                          # Self-hosted Inter & Outfit fonts
├── scripts/
│   ├── release.py                      # Publishes installer binary + updates storage/downloads/latest.json
│   └── run_eval.py                     # Golden evaluation runner (stub & --live modes)
├── windows-app/                        # Native C# / .NET 8 WinUI 3 Windows Desktop Client (AIVA 2.0)
│   ├── Aiva.sln                        # Solution (Aiva.Core, Aiva.Desktop, Aiva.Core.Tests)
│   ├── build-release.ps1               # Runs xUnit tests, publishes self-contained x64, compiles AIVA-Setup.exe
│   ├── installer/AivaSetup.iss         # Inno Setup 6 per-user installer script (AppVersion 2.0)
│   ├── src/Aiva.Core/                  # Protocol clients (Chat, Discovery, Management), DPAPI token store, WS agent, NAudio/SAPI
│   ├── src/Aiva.Desktop/               # WinUI 3 views (incl. ChatView split bubbles & DiscoveryView), ThemeTokens.xaml, SVG artwork
│   └── tests/Aiva.Core.Tests/          # 40 xUnit unit tests (validator, permissions, API & Discovery DTOs, config)
├── windows-agent/                      # Legacy Electron 33 companion app (historical reference only)
└── tests/                              # Backend regression, isolation, WS & download-site test suites
```

---

## 5. Design System & UI Conventions (`ThemeTokens.xaml` + `site/`)

- **Default Theme (Light — Japanese Minimal Warm Cream/Rose):**
  - Background `#FBF3EE`, Sidebar `#F7EDE6`, Cards `#FFF9F5`, Subtle Fills `#F2E4DC` / `#E8D8CE`, Borders `#E8DCD5` / `#D5C3B8`.
  - Ink `#3A2A25` (primary), `#5B4A44` (secondary), `#7A6A64` (muted).
  - Accents: Warm brown buttons `#6E4F45` (foreground `#FFF9F5`), Sun coral `#EE8472`, soft seigaiha wave corners, and 3-layer Fuji panorama SVGs (`hero-hills-back`, `hero-fuji`, `hero-clouds`, `hero-hills-front`).
- **Dark Theme (Warm Deep Plum-Charcoal — Zero Cyan/Indigo/Navy):**
  - Background `#17141C`, Sidebar `#1C1822`, Cards `#211D28`, Subtle Fills `#2A2433` / `#31283B`, Borders `#362F42` / `#4B4159`.
  - Ink `#F6ECE7` (primary), `#CBB9B2` (secondary), `#9D8C86` (muted), rose-brown accent `#C98C78` (`#17141C` ink on primary buttons), coral `#EE8472`, plus matching `-dark.svg` artwork (`aiva-mark-dark.svg`, `wave-corner-dark.svg`, `hero-*-dark.svg`).
- **Geometry & Typography:** Self-hosted `Outfit` (display wordmark) and `Inter` (body/UI), zero external font CDN calls. Content screens align inside centered `MaxWidth="880"` columns; command bars use `Height="56"`, `CornerRadius="28"` stadium capsules with `44x44` (`CornerRadius="22"`) Mic/Send buttons; pill buttons use explicit stadium radii (`CornerRadius="20"`/`"21"`, never `999` distortion).
- **Theme Hygiene:** All WinUI system accent, `ToggleButton`, `ToggleSwitch`, `CheckBox`, `TextBox` focus, and `FocusVisual` brushes are overridden in `ThemeTokens.xaml`. Dynamic C# controls resolve active theme brushes through `ThemeResourceHelper.GetBrush(this, ...)` and re-render on `ActualThemeChanged`.

---

## 6. Guidelines for LLM Prompt & Code Generation

When instructing an LLM to generate new features, UI changes, or fixes for AIVA:
1. **Preserve System Invariants:** Never compromise per-user data isolation, JWT/DPAPI authentication, device channel allowlists, or break regression tests (`python -m unittest discover tests`, `dotnet test windows-app\tests\Aiva.Core.Tests\Aiva.Core.Tests.csproj`).
2. **Respect the Hybrid Split & Protocol:** Cloud Linux VM has **no audio hardware**. All microphone capture, SAPI wake word, TTS playback, and OS automation run inside `windows-app/`, communicating strictly via the contracts in `docs/NATIVE_PROTOCOL.md`.
3. **Strict Design Tokens:** All Windows UI colors live in `windows-app/src/Aiva.Desktop/Themes/ThemeTokens.xaml` and resolve via `{ThemeResource ...}` or `ThemeResourceHelper` — zero hardcoded hex/RGB colors in views, zero cyan/blue Windows accent leakage, and explicit stadium `CornerRadius` matching control height (`H / 2`).
4. **Honest Backend Scope:** Build real screens only for backed endpoints; sections without backend support today (`Projects`, `Automation`, `Tools`) must display clean "Coming soon" placeholders rather than synthetic/mocked data.
5. **Privacy in Logs:** Server-side logging must use structured, non-PII format (`[VoicePipeline] stage=... duration_ms=... status=...`) and never log raw audio or private transcript content.

