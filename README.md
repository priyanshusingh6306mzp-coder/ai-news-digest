# AI News Digest

Automated tech and startup news pipeline that ingests multi-source feeds, deduplicates overlapping coverage into story clusters, extracts structured facts with an LLM, verifies claims against source text, and serves the ranked edition via FastAPI and SQLite.

## Overview

- **Sources:** TechCrunch Startups (RSS), Inc42 (RSS), YourStory (RSS), and YC Blog (HTML listing + article scraping via `trafilatura`).
- **4 Digest Sections:** `Fundraising`, `Talent Moves`, `Startups Hiring`, and `Company Spotlight` (strict Pydantic v2 schemas).
- **Grounding & Ranking:** Deterministic source verification flags ungrounded quotes, amounts, names, investors, or URLs (`needs_review=True`) without mutating model output, then ranks stories by source count, 48h recency decay, section weight, and review penalty.

## Pipeline Architecture

1. **Ingest (`app/pipeline/ingest.py`):** Fetch up to 25 items/source (10 articles for YC Blog) with retry/timeout isolation.
2. **Dedup (`app/processing/`):** Normalize URLs (`utm_*` stripped) and cluster events via batch TF-IDF cosine similarity (`0.55` threshold), `+0.15` shared-amount bonus, `+0.25` gated title boost, and roundup isolation.
3. **Prefilter (`app/prefilter.py`):** Drop roundups, items under 100 chars (`title + clean_text`), and stories older than 168h (undated kept).
4. **Extract (`app/llm/`):** Wrap untrusted article text in `<article_content>` tags, validate strict JSON against Pydantic + cluster `allowed_urls`, and retry once with validation feedback on failure.
5. **Verify (`app/verify.py`):** Check `source_urls`, normalized verbatim `evidence_span`, normalized amounts, word-boundary company/person/investor names, and hiring apply URLs.
6. **Rank (`app/rank.py`):** Score `2.0 * source_count + 3.0 * exp(-age_h / 48) + category_weight - (1.5 if needs_review)` and keep top 5 per section.
7. **Store (`app/storage/db.py`):** Persist runs and items atomically in SQLite (`DigestStore`) with idempotent upserts (`UNIQUE(run_id, cluster_id)`).
8. **Serve (`app/api/main.py`):** Render dark-mode HTML (`GET /`) and JSON endpoints (`GET /api/digest/latest`, `GET /api/runs`, `POST /api/runs`).

## Quickstart (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Run the offline test suite (84 tests, no API key required):

```powershell
.venv\Scripts\python.exe -m pytest -v -W error::ResourceWarning
```

Run a dry-run token and cost estimate on `data/snapshot.json` (no LLM calls):

```powershell
.venv\Scripts\python.exe -m scripts.dry_run_extract
```

Generate and save an edition to `data/digest.db`:

```powershell
# Safe offline mode using grounded MockLLM responses
.venv\Scripts\python.exe -m app.pipeline.run

# Live Groq mode (requires LLM_API_KEY in .env)
.venv\Scripts\python.exe -m app.pipeline.run --live --limit 5
```

Start the FastAPI web UI and JSON API:

```powershell
.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload
```

Endpoints:
- `GET /` — Dark-mode HTML edition with section cards, `RunStats` bar, and `Needs review` badges.
- `GET /api/digest/latest` — Latest saved edition JSON (`404` if empty).
- `GET /api/runs` — Recent run summaries (`limit` query param, default `10`).
- `POST /api/runs` — Trigger a new run (`live=false`, optional `limit`).

## Cost Control & Reliability

- **Provider & Defaults:** `OpenAICompatClient` (`app/llm/openai_compat.py`) targets Groq (`https://api.groq.com/openai/v1`, `openai/gpt-oss-20b`, `temperature=0.0`, `json_object` mode), while `MockLLM` remains the default for offline tests and demos.
- **Rate & Budget Guards:** Enforces a sliding-window TPM throttle (`LLM_TPM_LIMIT=8000`), honors `429` `retry-after` headers (up to 2 retries on `429`/timeouts/`5xx`), and stops cleanly when `LLM_MAX_TOKENS_PER_RUN=100000` is reached (recording `status="partial"` and `budget_exhausted=True` in `RunStats`).
- **Observed Sizing:** Dry-run prefiltering kept 54 of 69 snapshot clusters (`~61k` input / `~21.6k` output estimated tokens); a 5-cluster live smoke run used `~2,050` tokens/call (`~$0.0024` total at estimated `$0.17`/`$0.36` per 1M rates) with zero retries.
- **Anti-Hallucination:** Extraction schemas forbid extra fields (`extra="forbid"`), require `>= 15`-char verbatim `evidence_span`, and restrict `source_urls` to cluster URLs; `verify_item` flags any mismatch with `needs_review=True`.

## Known Gaps & Trade-offs

- **Startups Hiring:** Current RSS/blog feeds rarely include structured job postings, so this section is expected to be mostly empty and renders `"No qualifying items this edition"`.
- **Prefilter & Roundup Guard:** The 7-day / 100-char prefilter and substring roundup rule (`"daily"`, `";"`, etc.) intentionally trade minor headline edge cases to cut LLM spend and prevent multi-topic roundups from chaining unrelated clusters.
- **Architectural Decisions:** See [DECISIONS.md](DECISIONS.md) for the full decision log, live tuning evidence, and deferred scope.
