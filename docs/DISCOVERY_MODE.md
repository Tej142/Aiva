# AIVA Discovery Mode

Discovery Mode enables AIVA to research public engineering, UX, and assistant-behavior knowledge in the background while idle, curate structured notes behind safety and quality gates, and inject approved notes safely into prompts.

## Key Properties
- **Per-user isolation**: All tables (`discovery_settings`, `discovery_topics`, `discovery_runs`, `knowledge_items`, `knowledge_items_fts`) are isolated strictly by `user_id`.
- **Zero private leaks**: Search queries never include raw user text, names, phone numbers, emails, or file paths; usage-gap topics are mapped strictly to generic category labels.
- **Safety filters & SSRF defense**: HTTP/HTTPS only, loopback/private/link-local/metadata IP blocking (including redirect hops), `robots.txt` enforcement, 1 req/s per-domain throttling, 10s timeout, 2 MB cap, paywall/login skipping, and prompt-injection rejection (`ignore previous`, `system prompt`, `you must now`, tool names, shell commands, executable URLs).
- **Approval gate**: `response_guideline` and `interaction_pattern` items always require manual user approval (`status = pending`). Multi-domain corroboration is checked before assigning high confidence.
- **Latency & token guarantees**: Retrieval in `AgentOrchestrator._build_system_prompt` returns at most `5` approved notes under a `<= 600` token cap and `<= 50 ms` hard budget (skipping cleanly if exceeded or for simple device commands).

## REST API Contract (Windows & Android Clients)
All routes require `Authorization: Bearer <JWT>` and an active verified account (same auth middleware as `/api/*`). Both `/discovery/*` and `/api/discovery/*` paths are supported.

- `POST /discovery/toggle` — `{"enabled": true|false}` (stops running worker immediately when set `false`)
- `GET /discovery/status` — `{enabled, worker_running, circuit_open, items_saved_today, last_run, quotas, counts}`
- `POST /discovery/run-now` — `{"topic": "optional topic"}`
- `GET /discovery/items?status=&kind=&q=` — Filter by `status`, `kind`, and FTS5 query `q`
- `PATCH /discovery/items/{id}` — `{"action": "approve"|"reject"|"pin"|"unpin"}` or `{"status": ..., "pinned": true|false}`
- `DELETE /discovery/items/{id}` — Permanently deletes an owned note
- `GET /discovery/topics` — Lists per-user queued topics
- `POST /discovery/topics` — `{"topic": "...", "priority": 60}`
- `DELETE /discovery/topics?id=<topic_id>` (or `DELETE /discovery/topics/<topic_id>`)
- `GET /discovery/runs` — Recent per-user run history

## Agent Tools (Voice & Text)
- `discovery_set(mode="on"|"off")` — e.g. `"Aiva, discovery on"`
- `discovery_status()` — Check toggle state, counts, and daily quota usage
- `discovery_run_now(topic?)` — Run a topic immediately
- `discovery_search_notes(query)` — e.g. `"what did you learn about voice assistants"`

## Dry-Run Command
Preview what Discovery would extract and save for a topic without writing anything to SQLite:

```bash
python -m core.discovery.cli --dry-run --topic "voice assistant conversation design" --max-pages 3
```
