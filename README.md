# Transit MY

**Malaysia smart-city transit operations assistant powered by Hermes Agent, custom Python FastMCP, Neuro-Symbolic data cleaning, and PostgreSQL + pgvector**

A duty operator spots an abrupt drop in KTM Komuter ridership. Which corridors were hit hardest? Did demand recover the next day? Can the next shift recall the original incident after both application containers hard-restart?

Transit MY answers these questions end to end over live Malaysian public transport datasets (`data.gov.my`, CC BY 4.0). **[Open the command center](http://127.0.0.1:8501)** after startup to inspect the interactive Kuala Lumpur digital twin (**Live 3D**), compare multi-line baselines (**Analytics**), query persistent hybrid memory & security logs (**Memory**), test live JSON-RPC protocol calls (**MCP Studio**), or audit automated upstream sync & Neuro-Symbolic cleaning (**Data Pipeline & Quality** via the top-right `LIVE` telemetry menu).

## 1. Architecture

```mermaid
flowchart LR
    G[data.gov.my · CC BY 4.0] -->|HTTP HEAD ETag sync| W[data-sync worker · 6h]
    W --> P[Symbolic Fast Path + Neuro-Symbolic Agentic Cleaner]
    P -->|Atomic Parquet + Report| A[Shared Ridership Analytics]
    P -->|Audit Lineage| DB[(PostgreSQL 16 + pgvector)]
    A --> S[FastMCP Server · 8 tools · 2 resources]
    A -->|Read-only mount| D[Starlette Command Center · 8501]
    B[Browser] <-->|Loopback| D
    D -->|Read-only questions| R[Hermes Runner · 8001]
    D -->|Read-only JSON-RPC| S
    R --> H[NousResearch Hermes AIAgent]
    L[Cross-Restart Multi-Session Demo] --> H
    H <-->|Tool calling| O[LLM Provider · >=64K context]
    H <-->|Streamable HTTP / stdio| S
    S --> M[Hybrid Memory Store + Prompt Injection Guard]
    D -->|Read-only PG queries| M
    M --> E[Local FastEmbed BGE · 384d]
    M <--> DB
    DB --> V[pgvector_data persistent volume]
```

The custom Python [MCP server](src/city_ops/mcp_server/server.py) supports both Streamable HTTP and stdio transports. Its two schema resources describe dataset provenance, quality metrics, and sync state at `cityops://schema/datasets`, and hybrid retrieval / incident state-machine rules at `cityops://schema/memory`.

| MCP Tool | Purpose |
| --- | --- |
| `get_ridership_summary` | Period totals, weekday/weekend means, mode shares, extremes, and prior-period delta |
| `detect_ridership_anomalies` | Deterministic 28-day comparable-day Z-score & percentage drop detection with severity and incident key |
| `drilldown_komuter_od` | Hourly KTM Komuter origin–destination corridors, station activity, and peak hours |
| `search_ops_memory` | Hybrid semantic (`pgvector` cosine) + English full-text (`tsvector`) RRF search across entities, facts, and incidents |
| `sync_and_clean_datasets` | Whitelisted `HTTP HEAD` change detection on `storage.data.gov.my` and automated atomic cleaning when updated |
| `agentic_clean_records` | Neuro-Symbolic cleaning of quarantined dirty rows with Golden Station Ontology grounding and 3-round physics self-correction |
| `record_or_update_incident` | Idempotent incident creation, semantic/key deduplication, version evolution, and full snapshot audit trail |
| `upsert_fact_or_entity` | Versioned operational facts and deduplicated transit entities with source provenance |

## 2. One-command setup

Requirements: Windows PowerShell (or Linux/macOS with Docker Compose v2), Python 3.11+, and Docker Desktop running Linux containers.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_city_ops.ps1
```

Open **[http://127.0.0.1:8501](http://127.0.0.1:8501)**. The launcher creates `.venv`, installs dependencies, preserves existing `.env`, downloads and cleans both `data.gov.my` datasets, renders non-secret Hermes config, builds and starts all 5 containers (`postgres`, `mcp-server`, `data-sync`, `hermes-agent`, `dashboard`), reindexes embeddings, and runs idempotent cold-start memory bootstrap so hybrid search works immediately on a fresh install.

- Use `-CachedData` to reuse previously downloaded raw Parquet files.
- Use `-Embedding hash_fallback` for completely offline zero-download lexical vectors.
- Live LLM briefings, `Ask Hermes`, and the Agentic Cleaner LLM tier use `OPENAI_API_KEY` (default model `gpt-4.1-mini`, 1M context) configured privately in `.env`. The dashboard container receives **zero LLM credentials**. Never commit `.env` or generated `config/hermes/config.yaml`.

| Service | Default Endpoint / Role |
| --- | --- |
| Command Center (`dashboard`) | [http://127.0.0.1:8501](http://127.0.0.1:8501) (read-only Parquet mount, read-only PG default, 0 LLM keys) |
| FastMCP Server (`mcp-server`) | `http://127.0.0.1:8000/mcp` (8 tools, 2 resources, 0 destructive tools) |
| Auto-Sync Worker (`data-sync`) | Background Compose service (`scripts/fetch_and_clean_data.py --watch`, `HTTP HEAD` check every 6h) |
| PostgreSQL (`postgres`) | Host `127.0.0.1:5439`, Compose `postgres:5432` (`pgvector_data` persistent volume) |
| Hermes Runner (`hermes-agent`) | Compose-internal `http://hermes-agent:8001` (pinned `NousResearch/hermes-agent`) |

To stop services while preserving persistent memory:

```powershell
docker compose --profile full down
```

## 3. Key design decisions

### Shared deterministic analytics & synchronized workspace

Both the [dashboard](src/city_ops/dashboard/app.py) and MCP tools share one deterministic [analytics module](src/city_ops/data/analytics.py). Every observation compares against the preceding 28 calendar days of the same day type (weekday vs. weekend, `closed="left"`), flagging `|Z| >= 2.0` or drops `<= -15%`. Selecting any date from the flagged list, date picker, or Analytics chart synchronizes top KPI cards, 14-day sparklines, 24-hour 3D station flows, and the Analytics vertical highlight marker.

### Neuro-Symbolic Agentic Cleaning & zero-restart upstream sync

Passing millions of clean numeric Parquet rows through an LLM is costly and risks numeric hallucinations. Instead, Transit MY splits data hygiene into two tiers:

1. **Symbolic Fast Path ([pipeline.py](src/city_ops/data/pipeline.py))**: Processes 99%+ standard numeric rows in milliseconds (0 LLM cost). It preserves unreported/unopened transit lines as nullable `Int64` rather than zero-filling (preventing false outage alerts), selects the most complete row on duplicate dates, enforces `00:00–23:00` hourly keys, strips placeholder station names (`Unknown`), blocks prompt-injection strings, and writes atomically via staging directories.
2. **Neuro-Symbolic Agentic Cleaner ([agentic_cleaner.py](src/city_ops/data/agentic_cleaner.py))**: Quarantined drift/edge rows (e.g., station aliases such as `BTS` or `Sentral KL (KTM)`, non-standard times like `8:00 AM`, gate-loss `Unknown` records) are adjudicated against Malaysia's **Golden Station Ontology** with a **3-round physics self-correction loop**. Deterministic guardrails reject hallucinated stations, forbid altering raw ridership counts, and block guessing from `Unknown`; validation errors feed back to the LLM for self-repair, unverified rows are isolated, and every decision persists in PostgreSQL (`cleaning_decisions`).
3. **Automated Watermark Sync**: `data-sync` polls `storage.data.gov.my` via `HTTP HEAD` (`ETag` / `Last-Modified`). Unchanged files cost zero download bandwidth; upstream updates trigger atomic cleaning, Neuro-Symbolic dirty-pattern triage, and zero-restart hot reload across all running services.

### Persistent hybrid memory with atomic deduplication & audit trail

The [memory store](src/city_ops/memory/store.py) fuses `pgvector` HNSW cosine search (384-dimensional local FastEmbed `BAAI/bge-small-en-v1.5`) with PostgreSQL English `tsvector` full-text search via Reciprocal Rank Fusion (`k = 60`). An entity-scoped `pg_advisory_xact_lock` serializes concurrent observations: exact keys or active same-entity incidents with cosine similarity `>= 0.88` deduplicate (`occurrence_count += 1`, `version` unchanged), while material changes advance `version` and record before/after JSONB snapshots in `memory_incident_history`. Terminal states (`resolved`, `false_positive`) cannot silently reopen.

Reindex vectors in one transaction without altering business versions or audit history:

```powershell
docker compose --profile full run --rm --no-deps mcp-server python scripts/bootstrap_ops_memory.py --reindex
```

### Prompt-injection defense & least-privilege isolation

The [input sanitizer](src/city_ops/security/sanitizer.py) applies Unicode NFKC normalization, rejects control/zero-width characters, detects instruction override, role spoofing, SQL destruction, and tool-invocation payloads recursively across nested metadata, and never echoes untrusted payloads in error messages or audit logs. The browser playground locks write MCP tools with `HTTP 403`, mounts Parquet read-only, runs read-only database transactions by default, and delegates live `Ask Hermes` queries to an isolated container with a fresh `HERMES_HOME` per request.

## 4. Limitations and future improvements

- **Publisher cadence**: KTMB Komuter OD updates frequently while `ridership_headline` updates monthly, so the two datasets can have staggered end dates; the UI surfaces coverage bounds explicitly.
- **Root-cause attribution**: Ridership anomalies quantify magnitude and corridor concentration but do not prove operational cause without pairing service disruption logs, weather feeds, and public-holiday calendars.
- **Multilingual retrieval**: Local BGE-small and PostgreSQL English FTS target English queries; supporting Malay and Chinese operator queries requires switching to a multilingual embedding model and running `--reindex`.
- **Multi-user production hardening**: Current deployment assumes a single local operator on loopback; multi-tenant exposure would add OAuth/RBAC, per-role database grants, LLM budget quotas, and automated Slack/email shift-briefing delivery.

## 5. Datasets and attribution

| Publisher | Dataset | Cleaning & Processing |
| --- | --- | --- |
| Prasarana Malaysia & Keretapi Tanah Melayu Berhad (KTMB) | [Daily public transport ridership (`ridership_headline`)](https://data.gov.my/data-catalogue/ridership_headline) | Normalize dates, enforce non-negative `Int64`, prefer the most complete row on duplicate dates, preserve unreported modes as `null`. |
| KTMB | [Hourly Komuter OD ridership (`ridership_od_komuter`)](https://data.gov.my/data-catalogue/ridership_od_komuter) · [Annual Parquet](https://storage.data.gov.my/transportation/ktmb/komuter_2026.parquet) | Rolling 90-day window, strict `HH:00` validation, NFKC + injection screening, reject placeholder stations (`Unknown`), deduplicate on `(date, time, origin, destination)`, and Neuro-Symbolic triage on quarantined patterns. |

Both datasets are published via Malaysia's **data.gov.my** under **Creative Commons Attribution 4.0 International (CC BY 4.0)**. All cleaning reports, baseline calculations, anomaly flags, and operational summaries are derived by Transit MY and audited in `data/processed/data_quality_report.json`.

## 6. AI tools used & division of responsibility

To keep engineering accountability clear, development followed a structured human-led workflow with two AI coding assistants:

- **Author (Project Owner & Lead Engineer)**:
  - Defined the Malaysian smart-city transit monitoring use case, evaluated and selected the `data.gov.my` CC BY 4.0 datasets, and designed the end-to-end 5-container architecture.
  - Designed the 8-tool / 2-resource FastMCP contract, PostgreSQL + pgvector RRF hybrid memory & incident state machine, and adapted the **Neuro-Symbolic Agentic Cleaning** architecture (symbolic fast path + Golden Station Ontology + 3-round physics self-correction) from prior Data Hub work to numeric transit pipelines.
  - Defined security and least-privilege boundaries (credential-free read-only dashboard, zero destructive tools, zero-echo prompt-injection filtering), directed UI/UX refinement, verified cross-restart persistence, and produced the final 6-minute live walkthrough demonstration.
- **OpenAI Codex**: Implemented application modules, scripts, and frontend views following the author's architecture specifications and interface contracts.
- **Antigravity**: Acted as an independent reviewer and QA supervisor—auditing Codex's code, diagnosing edge-case and integration issues, enforcing security/lint gates, executing automated test suites and live browser verification, and consolidating redundant files.

*Runtime stack note*: At runtime, the system runs [NousResearch Hermes Agent](https://github.com/NousResearch/hermes-agent) (pinned commit `a892beb8c6cd46b828145f73bc1285ed9da787e2`), OpenAI `gpt-4.1-mini`, local FastEmbed (`BAAI/bge-small-en-v1.5`), and locally bundled Three.js r170 ([MIT](src/city_ops/dashboard/static/vendor/three-LICENSE.txt)) & Apache ECharts 5.6.0 ([Apache 2.0](src/city_ops/dashboard/static/vendor/echarts-LICENSE.txt)).

## 7. Automated tests & cross-restart multi-session demo

### Verification suite

Run lint and the consolidated 5-suite test set covering all 8 MCP tools, both resources, data cleaning + Neuro-Symbolic self-correction, hybrid memory persistence/deduplication, prompt-injection defense, and multi-session demo logic:

```powershell
.\.venv\Scripts\ruff.exe check src tests scripts
.\.venv\Scripts\python.exe -m pytest -q
```

### Scripted cross-restart multi-session demo

```powershell
.\.venv\Scripts\python.exe scripts/run_multisession_demo.py --mode live-llm
.\.venv\Scripts\python.exe scripts/run_multisession_demo.py --mode deterministic
```

1. **Session 1 (Investigate & Deduplicate)**: Hermes reads both schema resources, detects the `2026-11-09` KTM Komuter `-35.38%` drop (`14,870` vs. `23,011.4` 28-day baseline), drills down KL Sentral corridors, persists entity/fact/open incident (`v1`), and confirms a second scan deduplicates (`occurrence_count = 2`, `version = 1`).
2. **Hard Restart**: Docker Compose restarts both `city-ops-mcp-server` and `city-ops-hermes-agent` (verifying new container start timestamps while `pgvector_data` persists).
3. **Session 2 (Recall & Resolve)**: A brand-new Hermes session recalls the open incident from PostgreSQL, inspects `2026-11-10` recovery (`22,035` trips, `-4.24%`), transitions the same incident to `resolved` (`v2`, audit chain `created -> deduplicated -> resolved`), and writes the updated shift briefing.

Verified run artifacts are committed under [logs/demo_multisession_transcript.log](logs/demo_multisession_transcript.log) and [logs/demo_multisession_report.md](logs/demo_multisession_report.md).
