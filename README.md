# Transit MY

[![Live Demo](https://img.shields.io/badge/Live%20Demo-hermes.zwf--hub.duckdns.org-16a34a)](https://hermes.zwf-hub.duckdns.org)

**A smart-city transit assistant for Malaysia built with Hermes Agent, a Python MCP server, and PostgreSQL memory**

- **Live Demo**: https://hermes.zwf-hub.duckdns.org

Imagine you are on shift monitoring Klang Valley public transport. Suddenly, KTM Komuter ridership drops by 35% in one day. You need fast answers: *Which stations were affected? Did trips bounce back the next day? And if the system restarts overnight, will the AI assistant still remember yesterday's issue instead of starting from scratch?*

Transit MY solves this problem using free, official Malaysian transport data (`data.gov.my`, CC BY 4.0). Once running, open **[http://127.0.0.1:8501](http://127.0.0.1:8501)** to explore Kuala Lumpur's 3D rail flows (**Live 3D**), check daily trends (**Analytics**), inspect saved memory and safety checks (**Memory**), try the live tools directly (**MCP Studio**), or check data cleaning status (**Data Pipeline & Quality**, inside the top-right `LIVE` menu).

## 1. Architecture

```mermaid
flowchart LR
    G[data.gov.my Public Data] -->|Auto check every 6h| W[Auto-Sync Worker]
    W --> P[Data Cleaner: Fast Rules + AI Edge-Case Fixer]
    P --> A[Shared Ridership Analytics]
    P --> DB[(PostgreSQL + pgvector Memory)]
    A --> S[Python FastMCP Server: 8 Tools, 2 Schemas]
    A -->|Read-only| D[Web Dashboard :8501]
    B[Operator Browser] <--> D
    D -->|Read-only Q&A| R[Hermes Runner]
    R --> H[NousResearch Hermes Agent]
    H <--> O[LLM · >=64K context]
    H <-->|MCP| S
    S <--> DB
    D -->|Read-only| DB
```

The [Python MCP server](src/city_ops/mcp_server/server.py) works over both HTTP and stdio. Before calling any tool, Hermes can read two plain metadata guides: `cityops://schema/datasets` (what the data columns mean and how many bad rows were cleaned) and `cityops://schema/memory` (how memory search and incident updates work).

| Tool | What it does |
| --- | --- |
| `get_ridership_summary` | Gives total trips, weekday vs. weekend averages, and change compared to the previous period |
| `detect_ridership_anomalies` | Spots unusual drops or spikes by comparing each day against the past 28 similar days |
| `drilldown_komuter_od` | Breaks down hourly KTM Komuter trips by station, route, and peak hour |
| `search_ops_memory` | Searches saved entities, facts, and past incidents by both meaning and keywords |
| `sync_and_clean_datasets` | Checks if `data.gov.my` published newer files and automatically downloads and cleans them |
| `agentic_clean_records` | Cleans tricky dirty rows (like station typos or odd time formats) with AI + strict safety checks |
| `record_or_update_incident` | Saves a new incident, merges duplicates automatically, or updates an existing issue with history |
| `upsert_fact_or_entity` | Saves reusable facts (like normal baselines) and key stations or transit lines |

## 2. One-command setup

You need Windows PowerShell (or Linux/macOS with Docker Compose v2), Python 3.11+, and Docker Desktop running.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_city_ops.ps1
```

Then open **[http://127.0.0.1:8501](http://127.0.0.1:8501)**.

This single script handles everything: sets up Python, keeps your local `.env`, downloads and cleans the two official datasets, builds and starts all 5 containers (`postgres`, `mcp-server`, `data-sync`, `hermes-agent`, `dashboard`), builds the vector index, and loads initial real baselines into memory so search works right away.

- Add `-CachedData` if you already downloaded the raw files and want a faster start.
- Add `-Embedding hash_fallback` if you want to run completely offline without downloading the local embedding model.
- To use live AI answers (`Ask Hermes`), the live demo, or AI edge-case cleaning, put your `OPENAI_API_KEY` in `.env` (default model: `gpt-4.1-mini`). The web dashboard never sees your API key, and `.env` / `config/hermes/config.yaml` are ignored by Git.

| Service | Where it runs |
| --- | --- |
| Web Dashboard (`dashboard`) | [http://127.0.0.1:8501](http://127.0.0.1:8501) |
| MCP Server (`mcp-server`) | `http://127.0.0.1:8000/mcp` |
| Auto-Sync Worker (`data-sync`) | Runs in the background, checks `data.gov.my` every 6 hours |
| PostgreSQL (`postgres`) | `127.0.0.1:5439` (saves memory in a persistent Docker volume) |
| Hermes Runner (`hermes-agent`) | Internal container network (`http://hermes-agent:8001`) |

To stop everything without losing saved memory:

```powershell
docker compose --profile full down
```

## 3. Key design decisions

### Let Python do the math, not the LLM

Both the web UI and the MCP tools share [one analytics module](src/city_ops/data/analytics.py). Every day is compared against the past 28 matching weekdays or weekends (excluding the current day). Any drop of 15% or more—or a Z-score of 2 or higher—gets flagged. Because Python handles all numbers, the AI never has to guess or calculate ridership in its head. Picking any date on the dashboard updates the top numbers, 14-day mini charts, 3D station map, and Analytics view together.

### Two-step data cleaning + automatic daily updates

Running 1.7 million normal rows through an LLM would be slow, expensive, and risky. Instead, cleaning works in two simple layers:

1. **Fast rule layer ([pipeline.py](src/city_ops/data/pipeline.py))**: Cleans 99%+ of normal rows in seconds at zero AI cost. It drops bad dates, negative numbers, invalid hours (`24:00`), and `Unknown` station rows, removes duplicates by keeping the most complete record, and keeps missing values empty instead of turning them into `0` (so unopened train lines are never mistaken for a 100% crash).
2. **AI cleaner for messy edge cases ([agentic_cleaner.py](src/city_ops/data/agentic_cleaner.py))**: Only tricky rows that fail the fast rules—like station abbreviations (`BTS`), typos (`Batu Cave`, `Sentral KL (KTM)`), or odd times (`8:00 AM`)—go to an AI cleaner. A strict rule checker double-checks every AI fix against Malaysia's real station list and makes sure the AI never invents a station, never guesses `Unknown`, and never changes the ridership number. If a fix breaks a rule, the checker sends it back to the AI to retry (up to 3 times). Every decision is saved in PostgreSQL.
3. **Automatic updates**: Every 6 hours, `data-sync` sends a lightweight check to `data.gov.my`. If nothing changed, it downloads nothing. The moment new data is published, it downloads, cleans, and swaps the files safely—no container restart needed.

### Memory that survives restarts without duplicates

The [memory store](src/city_ops/memory/store.py) uses PostgreSQL + `pgvector` (with free local 384-dim FastEmbed vectors) combined with keyword search. That means searching `"KL train passenger volume slump"` still finds a saved `"KTM Komuter ridership drop"` record even when the exact words do not match.

When an anomaly is seen again, a database lock prevents race conditions and matches either the same key or a very similar open issue (`>= 0.88` similarity). Repeated sightings simply bump the counter instead of creating duplicate tickets. When the situation changes (like ridership recovering the next day), the same incident moves to a new version (`v1 -> v2`) while keeping the full before-and-after history.

To rebuild vectors without touching incident versions or history:

```powershell
docker compose --profile full run --rm --no-deps mcp-server python scripts/bootstrap_ops_memory.py --reindex
```

### Safe by default against prompt injection

All incoming text passes through [sanitizer.py](src/city_ops/security/sanitizer.py), which catches hidden zero-width characters, instruction overrides (`"Ignore previous instructions..."`), fake role tags, and SQL commands—even inside nested JSON. Blocked text is never echoed back. On top of that, no MCP tool can delete memory, the web dashboard runs read-only with zero API keys, and write tools return `HTTP 403` in the browser playground.

## 4. Limitations and future improvements

- **Update timing differs by source**: Hourly KTM Komuter data updates frequently, while national headline totals update monthly, so the two datasets can end on different dates.
- **Numbers show *what*, not *why***: Ridership drops tell us where traffic fell, but explaining the exact cause requires connecting service disruption alerts, weather data, and public holiday calendars.
- **Language coverage**: The local embedding model is tuned for English; supporting Malay and Chinese operator queries well would require a multilingual embedding model and a reindex.
- **Single-user local setup**: Right now this runs locally for one operator. For team production use, I would add user login and roles, API spending caps, and automatic Slack or email shift alerts.

## 5. Datasets and attribution

**Why I chose these two datasets:** Together they form a realistic city-operations workflow for Klang Valley—`ridership_headline` lets the agent monitor the daily macro pulse across Malaysia's rail and bus network to spot sudden drops, and `ridership_od_komuter` lets it drill down to the exact KTM Komuter stations, routes, and peak hours affected. Both are free, read-only, official government data with no API key required.

| Source | Dataset | How we clean it |
| --- | --- | --- |
| Prasarana Malaysia & KTMB | [Daily public transport ridership (`ridership_headline`)](https://data.gov.my/data-catalogue/ridership_headline) | Fix dates, keep non-negative whole numbers, keep the fullest row when dates repeat, and leave unreported lines empty instead of zero. |
| KTMB | [Hourly Komuter trips (`ridership_od_komuter`)](https://data.gov.my/data-catalogue/ridership_od_komuter) · [2026 Parquet](https://storage.data.gov.my/transportation/ktmb/komuter_2026.parquet) | Keep the latest 90 days, check `HH:00` hours, filter unsafe text and `Unknown` stations, deduplicate by date/hour/route, and log edge-case triage. |

Both datasets come from Malaysia's **data.gov.my** under **Creative Commons Attribution 4.0 International (CC BY 4.0)**. All cleaning counts, baselines, alerts, and summaries are produced by Transit MY and recorded in `data/processed/data_quality_report.json`.

## 6. AI tools used

I led the project end-to-end and used two AI coding assistants with clear roles:

- **My core ownership**:
  - Chose the Malaysian transit monitoring scenario, evaluated the `data.gov.my` datasets, and designed the overall 5-service architecture.
  - Defined the 8-tool / 2-schema MCP design, PostgreSQL hybrid memory & deduplication rules, and brought over the two-layer fast-rules + AI self-checking cleaning idea from my earlier Data Hub project to fit high-volume transit tables.
  - Set the security boundaries (no delete tools, read-only dashboard with no API keys, prompt-injection filtering), reviewed the UI and real data linkages, and prepared the final walkthrough video.
- **OpenAI Codex**: Helped write the Python modules, scripts, and web interface based on my design and specs.
- **Antigravity**: Supervised and reviewed Codex's code, checked edge cases and security rules, ran automated tests and browser checks, and helped trim redundant files.

*Open-source runtime components*: [NousResearch Hermes Agent](https://github.com/NousResearch/hermes-agent) (commit `a892beb8c6cd46b828145f73bc1285ed9da787e2`), OpenAI `gpt-4.1-mini`, local FastEmbed (`BAAI/bge-small-en-v1.5`), and locally bundled Three.js r170 ([MIT](src/city_ops/dashboard/static/vendor/three-LICENSE.txt)) & Apache ECharts 5.6.0 ([Apache 2.0](src/city_ops/dashboard/static/vendor/echarts-LICENSE.txt)).

## 7. Tests & cross-restart multi-session demo

### Running the tests

Run code style checks and all 5 test suites (covering all 8 MCP tools, both schemas, data cleaning + AI self-correction, memory persistence/dedup, prompt-injection defense, and demo logic):

```powershell
.\.venv\Scripts\ruff.exe check src tests scripts
.\.venv\Scripts\python.exe -m pytest -q
```

### Running the cross-restart demo

```powershell
.\.venv\Scripts\python.exe scripts/run_multisession_demo.py --mode live-llm
.\.venv\Scripts\python.exe scripts/run_multisession_demo.py --mode deterministic
```

What happens step by step:
1. **Session 1**: Hermes checks the schemas, finds the big `-35.38%` KTM Komuter drop on `2026-11-09` (`14,870` vs. `23,011.4` normal), inspects KL Sentral routes, saves the open incident (`v1`), and confirms a second check merges as a duplicate (`seen = 2`, still `v1`).
2. **Full Restart**: Docker restarts both the MCP server and Hermes Agent containers (memory survives in PostgreSQL).
3. **Session 2**: A brand-new Hermes session searches memory, remembers yesterday's open issue, checks `2026-11-10` recovery (`22,035` trips, `-4.24%`), updates the same incident to `resolved` (`v2`), and writes the follow-up briefing.

Real run logs and briefings are included in [logs/demo_multisession_transcript.log](logs/demo_multisession_transcript.log) and [logs/demo_multisession_report.md](logs/demo_multisession_report.md).
