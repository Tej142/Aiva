# 🧠 AIVA 2.0 (Artificial Intelligence Virtual Assistant)

**AIVA** is an event-driven, multi-user personal AI assistant uniting a headless Oracle Cloud micro-kernel (`aiva_server.py`), a typed tiered Agent Core (`core/agent/`), persistent per-user hybrid memory (`core/memory/`), autonomous background Discovery Mode (`core/discovery/`), a linked WhatsApp bridge (`services/whatsapp-bridge/`), and a native C# / `.NET 8` WinUI 3 Windows desktop client (`windows-app/`).

---

## 🌟 How AIVA 2.0 Works

```mermaid
graph TD
    Client["Native Windows App (WinUI 3) / Voice / WhatsApp"] -->|HTTPS + SSE + WSS| Server["aiva_server.py (Oracle Cloud VM)"]
    Server --> Gate["JWT Auth + Verification Gate"]
    Gate --> Router["TieredRouter (<10 ms: T0 / T1 / T2)"]
    Router --> Orch["AgentOrchestrator (26 Typed Tools + Risk Policy)"]

    Orch --> Memory["Unified MemoryEngine (SQLite FTS5 + Embeddings + Reminders)"]
    Orch --> Discovery["DiscoveryRetriever (<reference_notes>, <=600 tok, <=50 ms)"]
    Orch --> LLM["LLMGateway (Groq / Gemini / Mistral Failover Pools)"]
    Orch --> Actions["/ws/device Remote PC Commands + /ws/hud Push"]

    Worker["Idle DiscoveryWorker + SearXNG (127.0.0.1:8888)"] -->|Safe Fetch + LLM Gate| MemoryDB["SQLite knowledge_items + FTS5"]
    MemoryDB --> Discovery
```

---

## 🏗️ Core Architectural Components

### 1. ⚡ Agent Core, Tiered Routing & Risk Policy (`core/agent/`)
- **Tiered Router (`core/agent/router.py`, `<10 ms`, `RULE_COUNT = 9`):** Separates deterministic Tier 0 actions (`lock`, `screenshot`, `volume`, `open_app`) from fast Tier 1 tool-calling and deeper Tier 2 multi-step / web synthesis (`AgentOrchestrator`, `MAX_STEPS = 6`).
- **26 Typed Built-in Tools (`core/agent/tools/builtin.py`):** Device actions (`open_apps_urls`, `media_volume`, `keyboard_input`, `screenshot`, `power_control`, `file_access`, `device_info`, `queue_device_action`), web/browser (`web_research`, `web_fetch`, `browser_actions`), WhatsApp (`whatsapp_lookup_contact`, `whatsapp_send`, `whatsapp_read`, `whatsapp_search`, `whatsapp_inbox_status`, `whatsapp_read_messages`, `whatsapp_contact_preference`), memory/planning (`recall`, `create_reminder`, `calculate`, `escalate`), and Discovery Mode (`discovery_set`, `discovery_status`, `discovery_run_now`, `discovery_search_notes`).
- **Policy & Untrusted Fencing (`core/agent/policy.py`):** Confirms destructive operations (`shutdown`, `restart`, `sleep`, untrusted external recipients) and fences external web/WhatsApp content inside `<tool_result untrusted="true">`.

### 2. 🛡️ Multi-Provider Resilient LLM Engine (`core/agent/llm_gateway.py`)
- Cross-provider async key-pool failover across **Groq** (`openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`), **Gemini** (`gemini-3-flash-preview`, `gemini-3.1-flash-lite`, `gemini-2.5-flash-lite`), and **Mistral** (`mistral-small-latest`) with automatic 429/404 rotation and cooldowns.

### 3. 🌐 Autonomous Discovery Mode (`core/discovery/` + `deploy/searxng/`)
- **Safe Idle Research:** Runs in the background only when per-user `enabled = 1`, daily quotas remain, and the user is idle (`DISCOVERY_IDLE_MINUTES`), searching loopback **SearXNG** (`http://127.0.0.1:8888`), Wikipedia, Hacker News (Algolia), StackExchange, GitHub Search, and RSS feeds (`feedparser`).
- **SSRF & Prompt-Injection Defense:** HTTP/HTTPS only, blocks loopback/private/link-local/metadata IPs (re-checking redirects), honors `robots.txt`, extracts main text via `trafilatura`, rejects instruction-like prompt injections, and holds `response_guideline` / `interaction_pattern` items in `pending` until user approval in `DiscoveryView`.
- **Safe Prompt Injection:** Injects up to `5` approved per-user notes (`<= 600` tokens, `<= 50 ms`) inside `<reference_notes untrusted="true">`, bypassing simple device commands cleanly.

### 4. 🧠 Unified Multi-Tiered Memory Engine (`core/memory/`)
- **`MemoryEngine` (`core/memory/engine.py`):** Per-`user_id` SQLite (`storage/aiva.db`) storage combining FTS5 (`memories_fts`), Gemini embedding cache, semantic deduplication/superseding, quiet-hours reminders (`30s` tick scheduler), PII/secret filtering, and `<identity authoritative="true">` name pinning.

### 5. 💻 Native Windows Desktop App (`windows-app/` — `AIVA 2.0`) & OS Execution
- **Native WinUI 3 Client:** C# / `.NET 8` + `Windows App SDK 1.6` + `CommunityToolkit.Mvvm` packaged via Inno Setup 6 (`AIVA-Setup.exe`). No Electron runtime or embedded WebView chrome (`windows-agent/` is kept strictly as historical reference).
- **Features:** Passwordless Brevo email OTP login, Windows DPAPI token protection, split-aligned chat bubbles (`ChatView`), interactive `DiscoveryView`, tray persistence (`--background`), `Ctrl+Space` push-to-talk + Windows SAPI offline `"Hey AIVA"` wake word, NAudio 16 kHz capture + sequential MP3 playback, and allowlisted `/ws/device` Windows execution (`WindowsCommandExecutor`).

### 6. 💬 Linked WhatsApp Bridge & RBAC (`services/whatsapp-bridge/`)
- Node.js Baileys linked-device service on `127.0.0.1:3001` (`X-Bridge-Secret`) with per-user verification gates, deterministic credential challenges, FTS5-indexed private message archival (`whatsapp_messages`), and Whisper voice-note transcription on explicit read.

---

## 📁 Repository Directory Structure

```text
aiva/
├── aiva_server.py                      # Flask REST, SSE & WebSocket backend (/ws/device, /ws/hud)
├── main.py                             # Optional CLI terminal entry point
├── config/                             # Secrets (gitignored) & OS app lookup tables
├── core/
│   ├── runtime/                        # AIVAKernel, event bus, state manager, task queue
│   ├── agent/                          # TieredRouter, AgentOrchestrator, LLMGateway, policy, 26 tools
│   ├── discovery/                      # Planner, 6 search adapters, safe_fetch, extractor, safety/quality gates, retriever, worker, cli
│   ├── memory/                         # Unified MemoryEngine (SQLite + FTS5 + embeddings + reminders)
│   ├── agents/                         # Specialized Planner, Research, Browser, Observer & Memory agents
│   ├── planning/                       # Legacy DAG WorkflowEngine & dependency resolver
│   ├── execution/                      # ActionDispatcher & CapabilityRegistry
│   └── interaction/                    # InputHandler & ChatRuntime
├── deploy/
│   ├── aiva-whatsapp.service           # Systemd unit for Baileys Node bridge
│   └── searxng/                        # Loopback-only Docker Compose SearXNG deployment
├── docs/                               # Living architecture, protocol, Discovery, memory & status specs
├── scripts/
│   ├── release.py                      # Publishes AIVA-Setup.exe & updates storage/downloads/latest.json
│   └── run_eval.py                     # Golden evaluation suite runner
├── services/                           # Auth (OTP/JWT), DB, Voice (Whisper/Edge TTS), Device WS, WhatsApp
├── site/                               # Public Japanese-minimal download portal (https://aivaserve.duckdns.org)
├── windows-app/                        # Native C# / .NET 8 WinUI 3 Windows client (AIVA 2.0) & Inno Setup
├── windows-agent/                      # Legacy Electron 33 companion (historical reference only)
└── tests/                              # Backend pytest / unittest suites
```

---

## 🚀 Getting Started

### 1. Prerequisites
- Python 3.10+
- .NET 8 SDK (`net8.0-windows10.0.19041.0`) & Inno Setup 6 (for building the native WinUI 3 Windows desktop app in `windows-app/`)
- Google Chrome & ChromeDriver (for local browser automation)

### 2. Configuration & Secrets
Copy `.env.example` to `.env` in the project root:
```bash
cp .env.example .env
```
Configure your environment variables in `.env` (**never commit `.env`**):
```env
BREVO_API_KEY=               # Brevo transactional API key for sending email OTPs
BREVO_SENDER_EMAIL=          # Verified sender email in your Brevo account
BREVO_SENDER_NAME=           # Name displayed in OTP emails (e.g. AIVA Assistant)
JWT_SECRET=                  # Strong random hex string for signing JWT tokens
JWT_ACCESS_EXPIRY_MINUTES=30 # Access token validity in minutes
JWT_REFRESH_EXPIRY_DAYS=30   # Refresh token validity in days
AIVA_HOST=0.0.0.0
AIVA_PORT=5000
GROQ_API_KEY=                # Optional if defined in config/secrets.json
MISTRAL_API_KEY=             # Optional if defined in config/secrets.json
GEMINI_API_KEY=              # Optional if defined in config/secrets.json
TAVILY_API_KEY=              # Optional if defined in config/secrets.json

# Discovery Mode (Loopback SearXNG & Daily Quotas)
DISCOVERY_ENABLED_DEFAULT=0
SEARXNG_URL=http://127.0.0.1:8888
SEARXNG_SECRET=generate_a_random_64_character_hex_secret_here
DISCOVERY_DAILY_MAX_SEARCHES=100
DISCOVERY_DAILY_MAX_PAGES=200
DISCOVERY_DAILY_MAX_LLM_CALLS=150
DISCOVERY_MAX_STORAGE_MB=100
DISCOVERY_IDLE_MINUTES=2
```

---

## 🖥️ AIVA Native Windows Desktop App (`windows-app/` — `AIVA 2.0`)

The **AIVA 2.0 Desktop App** (native C# / `.NET 8` + WinUI 3) is the primary desktop interface for AIVA on Windows 10/11. It connects via HTTPS/SSE (`/api/chat/stream`) and persistent bidirectional WebSockets (`/ws/device`, `/ws/hud`) to execute local OS commands safely with a granular capability allowlist, DPAPI encrypted credentials, system tray hosting (`--background`), split-aligned chat bubbles, native Discovery review/approval UI, `Ctrl+Space` push-to-talk, and offline SAPI `"Hey AIVA"` wake word detection.

*(The legacy Electron `windows-agent/` client is retained only as historical protocol reference.)*

### 1. Running Tests & Building the Installer (`AIVA-Setup.exe`):
```powershell
powershell -ExecutionPolicy Bypass -File .\windows-app\build-release.ps1 -Version "2.0"
```
This runs the 40 `Aiva.Core.Tests` unit tests, publishes the self-contained `win-x64` WinUI 3 app, and generates the installer at:
`windows-app/dist/AIVA-Setup.exe`

To register the build into the website download manifest (`storage/downloads/latest.json`):
```powershell
python scripts/release.py --platform windows --file windows-app/dist/AIVA-Setup.exe --version 2.0 --filename AIVA-Setup.exe
```

---

## ☁️ Oracle Cloud Deployment & Loopback SearXNG

### 1. Ports to Open in Oracle VCN Security List & OS Firewall:
- Port `80` (HTTP) & Port `443` (HTTPS, proxied to `127.0.0.1:5000`)
- Keep `127.0.0.1:8888` (SearXNG) and `127.0.0.1:3001` (WhatsApp bridge) strictly loopback-bound — never expose publicly.

### 2. Running AIVA & SearXNG on Oracle Linux (`opc`):
```ini
# /etc/systemd/system/aiva.service
[Unit]
Description=AIVA Cloud Master Engine
After=network.target

[Service]
User=opc
WorkingDirectory=/home/opc/aiva
ExecStart=/usr/bin/python3.11 /home/opc/aiva/aiva_server.py
Restart=always
RestartSec=3
EnvironmentFile=/home/opc/aiva/.env

[Install]
WantedBy=multi-user.target
```
Start loopback SearXNG + backend:
```bash
cd /home/opc/aiva/deploy/searxng
sudo docker compose --env-file /home/opc/aiva/.env up -d
sudo systemctl daemon-reload
sudo systemctl enable --now aiva
```

### 3. Reverse Proxy & WebSocket (WSS) Configuration:

#### Option A: Cloudflare Tunnel (Recommended — Zero Port Forwarding):
Cloudflare Tunnel natively passes WebSockets with zero extra configuration:
```bash
cloudflared tunnel --url http://localhost:5000
```
This generates an `https://<subdomain>.trycloudflare.com` URL that handles both `https://` REST APIs and `wss://` WebSockets at `/ws/device`.

#### Option B: Caddy Reverse Proxy with Automatic HTTPS & WSS (Recommended for Oracle Cloud):
Caddy automatically provisions and renews Let's Encrypt TLS certificates, and natively handles WebSocket upgrades without manual header rewriting.

1. **Open Ports 80 & 443 in Oracle Cloud VM Firewall**:
```bash
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save
```
*(Also ensure Ingress rules for TCP 80 & 443 are added to your Oracle Cloud VCN Security List).*

2. **Install Caddy & Configure `/etc/caddy/Caddyfile`**:
```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install caddy
```

3. **Caddyfile Configuration** (`/etc/caddy/Caddyfile`):
```caddy
your-aiva-domain.com {
    # Reverse proxy both HTTP/HTTPS and WebSocket WSS to AIVA
    reverse_proxy 127.0.0.1:5000 {
        header_up Host {host}
        header_up X-Real-IP {remote_host}
        header_up X-Forwarded-For {remote_host}
        header_up X-Forwarded-Proto {scheme}
    }
}
```

4. **Start Caddy Service**:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now caddy
sudo systemctl reload caddy
```

#### Option C: Nginx Reverse Proxy with WSS Support:
If using Nginx, ensure the `Upgrade` headers are forwarded:
```nginx
server {
    listen 80;
    server_name your-aiva-domain.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name your-aiva-domain.com;

    ssl_certificate /etc/letsencrypt/live/your-aiva-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-aiva-domain.com/privkey.pem;

    # Standard Web UI and REST APIs
    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # WebSocket Real-time Command Channel
    location /ws/ {
        proxy_pass http://127.0.0.1:5000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 86400s;
        proxy_send_timeout 86400s;
    }
}
```

---

## 🎨 Japanese-Minimal Design System (`ThemeTokens.xaml` + `site/styles.css`)

AIVA 2.0 uses a shared Japanese-minimal design system across the native WinUI 3 app (`windows-app/src/Aiva.Desktop/Themes/ThemeTokens.xaml`) and the public download website (`site/styles.css`):

- **Default Theme (Light — Warm Cream/Rose):** `#FBF3EE` canvas, `#F7EDE6` sidebar, `#FFF9F5` elevated cards, `#6E4F45` warm brown primary buttons, `#EE8472` sun coral accents, and `#3A2A25` / `#5B4A44` ink.
- **Dark Theme (Warm Plum-Charcoal — Zero Cyan/Indigo Leakage):** `#17141C` canvas, `#1C1822` sidebar, `#211D28` cards, `#C98C78` rose-brown accent, `#EE8472` coral, and `#F6ECE7` / `#CBB9B2` ink, with dark SVG Fuji/seigaiha artwork variants.
- **Typography & Geometry:** Self-hosted `Outfit` & `Inter` fonts (zero external CDN requests), centered `MaxWidth="880"` content layout (`MaxWidth="1040"` for Discovery), split-aligned chat bubbles, and crisp stadium capsules (`Height="56"`, `CornerRadius="28"`).

*(The legacy Web/Electron CSS token file in `ui/tokens.css` & `windows-agent/` is retained only for historical reference.)*

---

## 🎙️ Jarvis-Style Voice Pipeline (Native WinUI 3 + Cloud STT/TTS)

AIVA features a real-time voice pipeline connecting native desktop audio capture (`NAudio`) and offline Windows SAPI wake-word recognition (`WakeWordService.cs`) to cloud Groq Whisper STT + sentence-chunked Edge Neural TTS over `/api/chat/stream`:

```mermaid
flowchart LR
    subgraph Client ["Native Windows Client (windows-app/)"]
        WAKE["Windows SAPI Wake Word
(Hey AIVA / Jarvis)"] --> CAPTURE["NAudio 16 kHz PCM
+ Auto-Silence VAD"]
        PTT["Push-To-Talk
(Ctrl+Space Global)"] --> CAPTURE
        CAPTURE --> PLAY["Sequential MP3 Playback
+ Barge-In Support"]
    end
    subgraph Cloud ["Oracle Cloud Backend"]
        STT["Groq Whisper Large v3
(/api/voice/transcribe)"]
        ORCH["AgentOrchestrator
+ First-Sentence Chunker"]
        TTS["Microsoft Edge Neural TTS
(PrabhatNeural / MohanNeural)"]
    end
    CAPTURE -->|Audio Stream| STT
    STT --> ORCH
    ORCH -->|audio_chunk SSE| TTS
    TTS -->|audio_base64| PLAY
```

### Key Capabilities
- **First-Sentence Audio Chunking:** `/api/chat/stream` emits sequential `audio_chunk` SSE events as sentences finish streaming rather than waiting for full LLM completion.
- **Offline Wake Word & Global Push-To-Talk:** Supports `"Hey AIVA"` / `"Jarvis"` via Windows SAPI (`WakeWordService.cs`) plus global `Ctrl+Space` (`NativeTrayService.cs`).
- **Voice Troubleshooting:** If microphone audio or playback fails on Windows, verify *Settings > Privacy & Security > Microphone*. The Oracle Cloud VM is headless and streams synthesized audio strictly to clients.

## 🧪 Automated Testing & CLI Checks
Run Discovery tests locally or on Oracle VM:
```bash
python -m pytest tests/test_discovery_mode.py -v
```
Run the Discovery pipeline dry-run (no database writes):
```bash
python -m core.discovery.cli --dry-run --topic "voice assistant conversation design" --max-pages 3
```
Run the .NET 8 client unit tests:
```powershell
dotnet test windows-app/tests/Aiva.Core.Tests/Aiva.Core.Tests.csproj
```

---

## 📖 System Context & LLM Ingestion
For full architectural, protocol, and continuity context when starting new LLM sessions, read [`docs/AIVA_SYSTEM_CONTEXT.md`](file:///d:/aiva/docs/AIVA_SYSTEM_CONTEXT.md) and [`AIVA_CONVERSATION_CONTEXT.md`](file:///d:/aiva/AIVA_CONVERSATION_CONTEXT.md).
