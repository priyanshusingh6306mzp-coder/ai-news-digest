# AI News Digest

Automated tech and startup news pipeline that ingests multi-source feeds, deduplicates overlapping coverage into story clusters, extracts structured facts with an LLM, verifies claims against source text, and serves the ranked edition via FastAPI and SQLite.

## Overview

- **Sources:** TechCrunch Startups (RSS), Inc42 (RSS), YourStory (RSS), and YC Blog (HTML listing + article scraping via `trafilatura`).
- **4 Digest Sections:** `Fundraising`, `Talent and Leadership Moves`, `Startups Hiring`, and `Company Spotlight` (strict Pydantic v2 schemas).
- **Grounding & Ranking:** Deterministic source verification flags ungrounded quotes, amounts, names, investors, or URLs (`needs_review=True`) without mutating model output, then ranks stories by source count (`2.0`), 48h recency decay (`3.0` max), category weight, and `-1.5` review penalty.

## Pipeline Architecture

1. **Ingest (`app/pipeline/ingest.py`):** Fetch up to 25 items/source with retry/timeout isolation (`10s` timeout, up to 3 attempts on timeout/5xx).
2. **Dedup (`app/processing/`):** Normalize URLs and cluster events via batch TF-IDF cosine similarity (`0.55` threshold), `+0.15` shared-amount bonus, `+0.25` gated title boost, and roundup isolation.
3. **Prefilter (`app/prefilter.py`):** Drop roundups, items under 100 chars (`title + clean_text`), and stories older than 168h (undated kept).
4. **Extract (`app/llm/`):** Wrap untrusted article text in `<article_content>` tags, validate strict JSON against Pydantic + cluster URLs, and retry once with validation feedback on failure.
5. **Verify (`app/verify.py`):** Check `source_urls`, normalized verbatim `evidence_span`, normalized amounts, word-boundary company/person/investor names, and hiring apply URLs.
6. **Rank (`app/rank.py`):** Score and rank verified stories into the four digest sections.
7. **Store (`app/storage/db.py`):** Persist runs, mode/model metadata, and items atomically in SQLite (`DigestStore`) with idempotent upserts (`UNIQUE(run_id, cluster_id)`).
8. **Export & Serve (`app/digest.py`, `app/api/main.py`):** Render deterministic Markdown/JSON editions (`edition.md`, `edition.json`) and serve the dark-mode UI and HTTP endpoints.

## Quickstart (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Run `pytest` offline (no API key required):

```powershell
.venv\Scripts\python.exe -m pytest -v -W error::ResourceWarning
```

Run a dry-run token and cost estimate on `data/snapshot.json` (no LLM calls):

```powershell
.venv\Scripts\python.exe -m scripts.dry_run_extract
```

Generate a saved edition in `data/digest.db`, export Markdown/JSON, or start the server:

```powershell
# Safe offline mode (MockLLM)
.venv\Scripts\python.exe -m app.pipeline.run

# Live Groq mode (requires LLM_API_KEY in .env)
.venv\Scripts\python.exe -m app.pipeline.run --live --limit 5

# Export the latest saved run to edition.md and edition.json
.venv\Scripts\python.exe -m app.digest --out examples

# Start FastAPI web UI and API
.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload
```

### API Endpoints

- `GET /` — Dark-mode HTML edition with section cards, mode/model badge, `RunStats` bar, and `Needs review` badges.
- `POST /editions/generate` — Run the pipeline with optional JSON body `{"live": false, "limit": null}`, save to SQLite, and write `data/edition.md` and `data/edition.json` (returns `400` if `live=true` without `LLM_API_KEY`).
- `GET /editions/latest` — Latest saved edition in CMS-ready JSON (`404` if empty).
- `GET /editions/latest.md` — Latest saved edition as `text/markdown` (`404` if empty).
- **Aliases:** `GET /api/digest/latest`, `GET /api/runs`, and `POST /api/runs` remain available as aliases.

## Mock vs Live Mode

- **Mock mode (default):** Runs without an API key using `MockLLM`. Every mock edition displays a visible `"Mock data, not real extraction"` banner in HTML and Markdown and sets `"mode": "mock"` in all JSON payloads.
- **Live mode:** Enabled via `--live` or `{"live": true}` when `LLM_API_KEY` is configured. Runs against `OpenAICompatClient` (`mode="live"`, recording the active model name).
- **Sample files:** The committed files in `examples/` (`clusters_sample.json`, `snapshot_sample.json`) come from a live ingestion run.

## Environment Variables

All environment variables read by `app/config.py` (matching `.env.example` exactly):

| Variable | Default | Meaning |
| --- | --- | --- |
| `DB_PATH` | `data/digest.db` | SQLite database file path for runs and digest items. |
| `LLM_PROVIDER` | `groq` | Provider identifier for the configured LLM service. |
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` | OpenAI-compatible base URL for live completion calls. |
| `LLM_MODEL` | `openai/gpt-oss-20b` | Model name used by `OpenAICompatClient`. |
| `LLM_API_KEY` | `""` | API key required for live extraction runs. |
| `LLM_TPM_LIMIT` | `8000` | Sliding-window tokens-per-minute throttle limit. |
| `LLM_MAX_TOKENS_PER_RUN` | `100000` | Per-run token budget cap (`status="partial"` if hit). |

## Cost Control, Reliability & Known Gaps

- **Observed Sizing (`DECISIONS.md`):** Prefiltering kept 54 of 69 snapshot clusters (`~61k` input / `~21.6k` output estimated tokens); a 5-cluster live smoke run used `~2,050` tokens/call (`~$0.0024` total) with zero retries.
- **Startups Hiring:** Current RSS/blog feeds do not include job postings, so this section is expected to be mostly empty and renders `"No qualifying items this edition."`
- **Prefilter & Roundup Guard:** The 7-day / 100-char prefilter and substring roundup rule (`"daily"`, `";"`, etc.) intentionally trade minor headline edge cases to reduce LLM spend and block roundup chaining. See [DECISIONS.md](DECISIONS.md) for the full architectural log.
