# 🧠 AIVA System State & Conversation Continuity Guide

> **Last Updated:** 2026-12-05  
> **Live Cloud Domain:** `https://aivaserve.duckdns.org` (Oracle Cloud VM `opc@140.245.254.83`, Oracle Linux 9.8)  
> **Primary Desktop Client:** `AIVA 2.0` (`windows-app/`, native C# / `.NET 8` + WinUI 3)

This document preserves the current architecture, deployed production state, recent milestones, and active next steps for **AIVA (Artificial Intelligence Virtual Assistant)** so any developer or AI assistant can resume work immediately without context loss.

For the full technical specification, see [`docs/AIVA_SYSTEM_CONTEXT.md`](file:///d:/aiva/docs/AIVA_SYSTEM_CONTEXT.md).

---

## 📌 1. Current Architecture Overview

AIVA operates as a **Hybrid Cloud + Native Desktop** system:

- **Cloud Backend (`aiva_server.py`, Oracle Cloud VM `aiva.service`):**
  - Headless Python `3.11` Flask + WebSocket (`/ws/device`, `/ws/hud`) micro-kernel ([`core/runtime/kernel.py`](file:///d:/aiva/core/runtime/kernel.py)) backed by per-user isolated SQLite (`storage/aiva.db`, WAL mode).
  - **Agent Core (`core/agent/`, `AIVA_AGENT_CORE=1`):** Sub-10 ms `TieredRouter` (`T0`/`T1`/`T2`), `AgentOrchestrator` (`MAX_STEPS = 6`), `LLMGateway` (Groq / Gemini / Mistral key pools with automatic fallback), Risk Policy (`core/agent/policy.py`), and **26 typed tools** ([`core/agent/tools/builtin.py`](file:///d:/aiva/core/agent/tools/builtin.py)).
  - **Unified Memory Engine (`core/memory/`):** Single per-`user_id` facade (`MemoryEngine`) with FTS5, Gemini embeddings (`300 ms` timeout), semantic consolidation, quiet-hours reminders (`30s` tick loop), and `<identity authoritative="true">` name pinning.
  - **Discovery Mode (`core/discovery/` + `deploy/searxng/`):** Autonomous idle internet research behind loopback SearXNG (`http://127.0.0.1:8888`, Docker `aiva-searxng`), Wikipedia, HN Algolia, StackExchange, GitHub Search, and RSS feeds. Enforces SSRF guards, `robots.txt`, `trafilatura` extraction, strict LLM JSON schema validation, prompt-injection filters, approval gating for behavioral guidelines, and per-user FTS5 retrieval (`<= 5` items, `<= 600` tokens, `50 ms` budget).
  - **WhatsApp Subsystem (`services/whatsapp-bridge/`, `aiva-whatsapp.service`):** Dedicated Node.js Baileys bridge on `127.0.0.1:3001`, Entry A/B credential verification gate, FTS5-indexed private archival (`whatsapp_messages`), and untrusted fencing (`<whatsapp_message untrusted="true">`).
- **Native Windows Desktop Client (`windows-app/`, `AIVA 2.0`):**
  - Built in C# / `.NET 8` + WinUI 3 (`Windows App SDK 1.6`, `CommunityToolkit.Mvvm`, `NAudio`, Windows SAPI `System.Speech`, DPAPI credential store).
  - Speaks `/api/*`, `/discovery/*`, `/api/chat/stream` (SSE + sentence-chunked Edge TTS), `/ws/device`, and `/ws/hud` ([`docs/NATIVE_PROTOCOL.md`](file:///d:/aiva/docs/NATIVE_PROTOCOL.md)).
  - Japanese-Minimal design system (`ThemeTokens.xaml`): Warm Cream/Rose Light default + Deep Plum-Charcoal Dark mode, split-aligned chat bubbles (`ChatView.xaml`), and dedicated `DiscoveryView.xaml`.
  - Legacy Electron wrapper (`windows-agent/`) is retired and kept only for historical protocol reference.
- **Public Download Site (`site/`, `scripts/release.py`):**
  - Served at `https://aivaserve.duckdns.org/`, reading dynamic Windows release metadata (`storage/downloads/latest.json`) via `/api/releases/latest`.

---

## ✅ 2. Recent Completed Milestones (Up to `AIVA 2.0`, 2026-12-05)

1. **Discovery Mode Implemented & Deployed Live (`core/discovery/`, `deploy/searxng/`, `DiscoveryView.xaml`):**
   - Deployed 26 backend/Discovery files to Oracle VM (`140.245.254.83`), installed `trafilatura 2.4.0` & `feedparser 6.0.14`, installed Docker CE & started loopback SearXNG (`127.0.0.1:8888->8080/tcp`).
   - Verified `16/16` tests passing in [`tests/test_discovery_mode.py`](file:///d:/aiva/tests/test_discovery_mode.py) (both on VM and locally) and `40/40` in `Aiva.Core.Tests`.
   - Live Oracle VM DB verified with `17` completed runs, `249` saved notes (`162` approved, `87` pending), and active `discovery_search_notes` tool lookups (`5.4 ms`). See [`discovery mode outcomes.md`](file:///d:/aiva/discovery%20mode%20outcomes.md).
2. **`AIVA 2.0` Desktop Release Built & Published:**
   - Fixed chat UI alignment and removed raw `{}` tool-call artifacts; right-aligned user bubbles and left-aligned AIVA response bubbles inside the centered `880px` column (`ChatView.xaml`).
   - Added native Discovery management tab (`NavDiscovery` -> `DiscoveryView.xaml`) to toggle Discovery Mode, trigger manual runs, review/approve/reject/pin notes, manage topics, and inspect run history.
   - Packaged [`AIVA-Setup.exe`](file:///d:/aiva/windows-app/dist/AIVA-Setup.exe) (`46,773,019` bytes / `44.6 MB`, SHA-256 `ef91e70119cac43c1427cbef17a6af3336fff9ed8e5c162137b03248916bfaf4`) and published via `scripts/release.py` to Oracle Cloud and local `Downloads`.
3. **Early Legacy Milestones Preserved:**
   - Alexa Skills Kit continuous conversation (`HOW_TO_CONNECT_ALEXA.md`), Chrome anti-bot stealth & tab deduplication, Win32 UI primitives (`tools/ui_controller.py`), and WhatsApp Web automation remain intact in the codebase.

---

## ⚠️ 3. Active Findings & Immediate Next Steps

1. **Fix Automatic Discovery Retrieval `> 50 ms` Timeout (`core/discovery/retriever.py`):**
   - **Live audit finding (2026-12-04):** While explicit `discovery_search_notes` tool calls succeed in `~5.4 ms`, automatic `<reference_notes>` injection in `AgentOrchestrator._build_system_prompt()` skipped `4/4` live turns (`[DiscoveryRetrieve] Skipped after vector rerank (94.5–97.2ms > 50.0ms)`) because `_vector_rerank` called remote `EmbeddingProvider.get_embedding_sync` when the query wasn't cached (~700–1000 ms HTTPS roundtrip on VM).
   - **Fix:** Switch `_vector_rerank` to cache-only SQLite lookup (`store.get_cached_embedding`) and keep FTS5 candidates (`3–13 ms`) as fallback if optional vector rerank exceeds its sub-budget, then redeploy `core/discovery/retriever.py` to Oracle VM.
2. **Optional Noise Cleanup (`core/discovery/worker.py`):**
   - Once the daily quota is hit, `DiscoveryScheduler` logs a `skipped_budget` row to `discovery_runs` every tick; consider rate-limiting or coalescing repeated `skipped_budget` rows per UTC day.

---

## 📂 4. Key Reference Documents & Commands

- **Master System Context (LLM Ingestion):** [`docs/AIVA_SYSTEM_CONTEXT.md`](file:///d:/aiva/docs/AIVA_SYSTEM_CONTEXT.md)
- **Current App & Release Status:** [`docs/CURRENT_APP_STATUS.md`](file:///d:/aiva/docs/CURRENT_APP_STATUS.md)
- **Discovery Mode Spec & API Contract:** [`docs/DISCOVERY_MODE.md`](file:///d:/aiva/docs/DISCOVERY_MODE.md)
- **Native Windows Protocol Spec:** [`docs/NATIVE_PROTOCOL.md`](file:///d:/aiva/docs/NATIVE_PROTOCOL.md)
- **Agent Architecture (Tiers, Tools, Policy):** [`docs/AGENT_ARCHITECTURE.md`](file:///d:/aiva/docs/AGENT_ARCHITECTURE.md)
- **Build Windows Installer:** `powershell -ExecutionPolicy Bypass -File .\windows-app\build-release.ps1 -Version "2.0"`
- **Publish Release to Website:** `python scripts/release.py --platform windows --file windows-app/dist/AIVA-Setup.exe --version 2.0 --filename AIVA-Setup.exe`
- **Discovery Dry-Run CLI:** `python -m core.discovery.cli --dry-run --topic "voice assistant conversation design" --max-pages 3`

---

## 💡 Prompt for Future AI Conversations:
> *"Please read [`docs/AIVA_SYSTEM_CONTEXT.md`](file:///d:/aiva/docs/AIVA_SYSTEM_CONTEXT.md) and [`AIVA_CONVERSATION_CONTEXT.md`](file:///d:/aiva/AIVA_CONVERSATION_CONTEXT.md) to load the full AIVA 2.0 system architecture, Discovery Mode pipeline, recent verification findings, and active next steps before making changes."*
