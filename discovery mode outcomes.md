# Discovery Mode Deployment & Verification Outcomes

Executed on **2026-12-04** across local Windows workstation (`d:\aiva`) and Oracle Cloud VM (`opc@140.245.254.83`, Oracle Linux Server 9.8 `x86_64`, public domain `https://aivaserve.duckdns.org`).
*(Note: secret keys such as `SEARXNG_SECRET` and transient auth tokens are omitted intentionally.)*

---

## 1. Local Discovery Dry-Run CLI (`--max-pages 2`)
- **Command:**
  ```powershell
  python -m core.discovery.cli --dry-run --topic "voice assistant conversation design" --max-pages 2
  ```
- **Outcome:** Exit code `0` (`Database initialized at: :memory:` — zero writes to SQLite).
- **Metrics & Extracted Preview (`would_save`: 10 items, `rejected`: 0):**
  - `"status": "completed"`, `"searches": 2`, `"pages": 2`, `"llm_calls": 2`
  - Fetched live from `https://en.wikipedia.org/wiki/Virtual_assistant` and `https://en.wikipedia.org/wiki/Amazon_Alexa`:
    - `how_to` (`0.92`, `status: "approved"`): *Use Natural Language for Commands*, *Wake-word Precision* (`0.92`), *Skill Extension* (`0.88`)
    - `trend` (`0.88`/`0.90`, `status: "approved"`): *AI Chatbots Boost VA Capabilities*, *Generative AI Adoption*
    - `domain_fact` (`0.80` -> `pending`; `0.85` -> `approved`): *Early Speech Recognition Milestones*, *Multilingual Support*
    - `response_guideline` (`0.49` low-confidence single-domain, `status: "pending"`): *Avoid Anthropomorphism*
    - `interaction_pattern` (`0.49` low-confidence single-domain, `status: "pending"`): *Voice and Text Dual Input*, *Activation Methods*

---

## 2. Backend & SearXNG Sync to Oracle Cloud VM
- **Files Synced (26 files via `discovery_patch.tar.gz` -> `/home/opc/aiva`, preserving VM `.env`, `storage/`, and `config/secrets.json`):**
  - `aiva_server.py`, `services/database_service.py`, `core/runtime/kernel.py`, `core/agent/orchestrator.py`, `core/agent/policy.py`, `core/agent/tools/builtin.py`
  - `core/discovery/*` (`__init__.py`, `__main__.py`, `cli.py`, `config.py`, `extractor.py`, `planner.py`, `quality_gate.py`, `retriever.py`, `safe_fetch.py`, `safety_filter.py`, `search_adapters.py`, `store.py`, `worker.py`)
  - `deploy/searxng/*` (`docker-compose.yml`, `settings.yml`, `README.md`)
  - `requirements.txt`, `.env.example`, `docs/DISCOVERY_MODE.md`, `tests/test_discovery_mode.py`
- **Outcome:** Exit code `0`; all 26 files extracted cleanly under `/home/opc/aiva`.
- **Service inspection:** Confirmed `aiva.service` executes `/usr/bin/python3.11 /home/opc/aiva/aiva_server.py` as user `opc`.

---

## 3. Oracle VM Python Dependencies & Docker Engine Setup
- **Commands executed on VM:**
  ```bash
  /usr/bin/python3.11 -m pip install --disable-pip-version-check trafilatura feedparser pytest
  sudo dnf -y install dnf-plugins-core
  sudo dnf config-manager --add-repo https://download.docker.com/linux/rhel/docker-ce.repo
  sudo dnf -y install docker-ce docker-ce-cli containerd.io docker-compose-plugin
  sudo systemctl enable --now docker
  sudo usermod -aG docker opc
  ```
- **Outcome:** Exit code `0`.
  - Installed Python packages (Python `3.11.13`): `trafilatura 2.4.0`, `feedparser 6.0.14`, `pytest 9.2.0` (plus `htmldate 1.11.0`, `courlan 1.5.0`, `dateparser 1.5.1`).
  - Installed Docker packages: `Docker version 29.10.1`, `Docker Compose version v5.8.1`, `docker.service` enabled & running.

---

## 4. Oracle VM `.env` Configuration & Loopback SearXNG Startup
- **Environment variables added safely to `/home/opc/aiva/.env` (`chmod 600`):**
  - `SEARXNG_URL=http://127.0.0.1:8888`
  - `SEARXNG_SECRET=<redacted 64-char hex secret>`
  - `DISCOVERY_DAILY_MAX_SEARCHES=100`
  - `DISCOVERY_DAILY_MAX_PAGES=200`
  - `DISCOVERY_DAILY_MAX_LLM_CALLS=150`
  - `DISCOVERY_MAX_STORAGE_MB=100`
  - `DISCOVERY_IDLE_MINUTES=2`
- **SearXNG startup command:**
  ```bash
  cd /home/opc/aiva/deploy/searxng
  sudo docker compose --env-file /home/opc/aiva/.env up -d
  ```
- **Loopback & JSON verification outcomes:**
  - `sudo ss -tlnp | grep 8888`:
    ```text
    LISTEN 0      4096       127.0.0.1:8888       0.0.0.0:*    users:(("docker-proxy",pid=1688151,fd=8))
    ```
  - `sudo docker ps --filter name=aiva-searxng`:
    ```text
    NAMES          STATUS          PORTS
    aiva-searxng   Up 27 seconds   127.0.0.1:8888->8080/tcp
    ```
  - Live local query `curl -sS "http://127.0.0.1:8888/search?q=voice+assistant+design&format=json"`:
    - Returned `results_count: 20` valid JSON results (`sample_title`: *Voice Assistant designs, themes, templates and ... - Dribbble*).

---

## 5. Oracle VM Pytest Suite & Live SearXNG Dry-Run
- **VM Discovery pytest run (`/usr/bin/python3.11 -m pytest tests/test_discovery_mode.py -v`):**
  - Outcome: **`16 passed, 0 failed`** (`34.10s`).
  - Covered: SQLite schema & FTS5 tables, JWT/gate auth & toggle/topics/items/runs isolation, SSRF direct/DNS/redirect blocks, `robots.txt` allow/disallow, domain blocklist, 2 MB size cap, 1 req/sec rate limit, paywall skip, all 6 search adapters + retry/failure isolation, prompt-injection filters, JSON schema validation, topic planner PII redaction, worker idle gating, budget enforcement, toggle-off cancellation, circuit breaker, nightly cleanup, 50 ms / 600-token retrieval, simple device command skip, 4 Discovery tools, HTTP approval flow, and CLI `--dry-run`.
- **VM Live Dry-Run CLI (`/usr/bin/python3.11 -m core.discovery.cli --dry-run --topic "voice assistant conversation design" --max-pages 1`):**
  - Initial note: sourcing `.env` directly in `bash` failed on an existing unquoted value (`BREVO_SENDER_NAME=AIVA Assistant`), whereas running Python directly loads `.env` natively via `config.py`/`whatsapp_config`.
  - Outcome: Exit code `0`, `"status": "completed"`, `"searches": 1`, `"pages": 1`, `"llm_calls": 1`, returned **5** clean `would_save` items using `trafilatura` + VM `LLMGateway` (including `response_guideline` / `interaction_pattern` gated at `status: "pending"`, `confidence: 0.49`) with zero DB writes.

---

## 6. Restart `aiva.service` & Verify Live Cloud Endpoints
- **Command:** `sudo systemctl restart aiva`
- **Startup timing note:** First immediate check (`sleep 4`) hit transient `502 Bad Gateway` while Python finished startup imports; backend bound `127.0.0.1:5000` cleanly ~11 seconds after start (`[AIVA] Runtime kernel started`, `Device connected: 'CHARAN-LAP'`).
- **Post-warmup verification outcomes:**
  - `systemctl is-active aiva docker`: `active` / `active`
  - `GET https://aivaserve.duckdns.org/health`:
    ```json
    {"devices_online":1,"kernel_active":true,"status":"healthy"}
    ```
  - `GET https://aivaserve.duckdns.org/discovery/status` (unauthenticated):
    - `HTTP 401`: `{"message":"Authentication required. Please log in.","status":"error"}`
  - `GET https://aivaserve.duckdns.org/api/discovery/status` (unauthenticated):
    - `HTTP 401`: `{"message":"Authentication required. Please log in.","status":"error"}`

---

## 7. Build & Publish `AIVA 2.0` Windows Installer
- **Build (`build-release.ps1 -Version "2.0"`):**
  - `Aiva.Core.Tests`: **`40 passed, 0 failed, 0 skipped`** (`361 ms`, includes `DiscoveryProtocolTests`).
  - `dotnet publish` (`Aiva.Desktop`, `win-x64` self-contained): **`0 Errors`**.
  - Inno Setup 6 compiled `D:\aiva\windows-app\dist\AIVA-Setup.exe` in `40.156 sec`.
- **Published Locations & Artifact Metadata:**
  - `size_bytes`: `46773019` (`44.6 MB`)
  - `sha256`: `ef91e70119cac43c1427cbef17a6af3336fff9ed8e5c162137b03248916bfaf4`
  - Local Downloads copy updated: `C:\Users\cool\Downloads\AIVA-Setup.exe` (verified matching size & SHA-256).
  - Oracle VM release manifest & download updated via `release.py`.
- **Live Cloud Download Verification:**
  - `GET https://aivaserve.duckdns.org/api/releases/latest`: returns `"name": "AIVA 2.0 for Windows"`, `"version": "2.0"`, `"sha256": "ef91e70119cac43c1427cbef17a6af3336fff9ed8e5c162137b03248916bfaf4"`.
  - `HEAD https://aivaserve.duckdns.org/downloads/AIVA-Setup.exe`: `HTTP/1.1 200 OK`, `Content-Length: 46773019`.
