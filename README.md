# AI News Digest

Automated tech and startup news pipeline that ingests multi-source feeds, deduplicates overlapping coverage into story clusters, extracts structured facts with an LLM, verifies claims against source text, and serves the ranked edition via FastAPI and SQLite.

**Design principle:** the LLM *extracts*, plain Python *verifies*. Every item carries its source URLs and a verbatim evidence quote, and a deterministic checker flags anything the source text does not support.

**Tested with:** Python 3.14, with versions pinned in `requirements.txt`. The test suite (92 tests) runs offline with no API key.

## Overview

- **Sources:** TechCrunch Startups (RSS), Inc42 (RSS), YourStory (RSS), and YC Blog (HTML listing + article scraping via `trafilatura`).
- **4 Digest Sections:** `Fundraising`, `Talent and Leadership Moves`, `Startups Hiring`, and `Company Spotlight` (strict Pydantic v2 schemas).
- **Grounding & Ranking:** Deterministic source verification flags ungrounded quotes, amounts, names, investors, or URLs (`needs_review=True`) without mutating model output, then ranks stories by source count (`2.0`), 48h recency decay (`3.0` max), category weight, and a `-1.5` review penalty.

## Pipeline Architecture

1. **Ingest (`app/pipeline/ingest.py`):** Fetch up to 25 items/source with retry/timeout isolation (`10s` timeout, up to 3 attempts on timeout/5xx).
2. **Dedup (`app/processing/`):** Normalize URLs and cluster events via batch TF-IDF cosine similarity (`0.55` threshold), `+0.15` shared-amount bonus, `+0.25` gated title boost, and roundup isolation.
3. **Prefilter (`app/prefilter.py`):** Drop roundups, items under 100 chars (`title + clean_text`), and stories older than 168h (undated kept).
4. **Extract (`app/llm/`):** Wrap untrusted article text in `<article_content>` tags (closing tags inside the text are escaped), validate strict JSON against Pydantic + cluster URLs, and retry once with validation feedback on failure. One failing cluster never stops the run.
5. **Verify (`app/verify.py`):** Check `source_urls`, normalized verbatim `evidence_span`, normalized amounts, word-boundary company/person/investor names, and hiring apply URLs. See the table below.
6. **Rank (`app/rank.py`):** Score and rank stories into the four digest sections. Flagged stories are kept but penalized and shown with a `Needs review` badge.
7. **Store (`app/storage/db.py`):** Persist runs, mode/model metadata, and items atomically in SQLite (`DigestStore`) with idempotent upserts (`UNIQUE(run_id, cluster_id)`).
8. **Export & Serve (`app/digest.py`, `app/api/main.py`):** Render deterministic Markdown/JSON editions (`edition.md`, `edition.json`) and serve the dark-mode UI and HTTP endpoints.

## What the verifier checks

The verifier never edits a value; it only sets `needs_review` and records a reason.

| Check | What must hold |
| --- | --- |
| Source URLs | Every `source_url` belongs to the story's cluster (URLs normalized first) |
| Evidence quote | `evidence_span` (min. 15 chars) appears in the cluster text after normalizing case, whitespace, quotes and dashes |
| Amount | The normalized amount (for example `$45M`, `Rs 201 Cr`) matches an amount found in the source text |
| Names | Company, person and each investor appear in the text, matched on word boundaries (so "Ola" does not match "Motorola") |
| Apply URL | A hiring `apply_or_source_url`, when set, is a cluster URL or appears in the text |

## Project structure

```text
app/
  api/main.py        FastAPI app and endpoints
  llm/               prompts, client, extraction loop, cost estimate
  pipeline/          ingestion and run orchestration
  processing/        URL normalization, clustering
  storage/db.py      SQLite store
  digest.py          Markdown/JSON edition export
  prefilter.py       pre-LLM filtering
  rank.py            scoring and ranking
  verify.py          deterministic grounding checks
examples/            sample edition.md / edition.json and snapshot samples
scripts/             dry-run estimator and helper scripts
tests/               offline tests (mocked LLM, saved fixtures)
DECISIONS.md         architectural decision log
SPEC.md              task specification
```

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

Run a dry-run token and cost estimate (no LLM calls). It uses `data/snapshot.json` if present, otherwise the committed `examples/snapshot_sample.json`, with the reference time pinned to the sample's newest item so the output is reproducible:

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

# Start FastAPI web UI and API (Swagger UI at /docs)
.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload
```

### API Endpoints

- `GET /` : Dark-mode HTML edition with section cards, mode/model badge, `RunStats` bar, and `Needs review` badges.
- `POST /editions/generate` : Run the pipeline with optional JSON body `{"live": false, "limit": null}` (`limit <= 0` or `null` means no limit in mock mode; `live=true` defaults to `LIVE_API_DEFAULT_LIMIT = 10` when no positive limit is given), save to SQLite, and write `data/edition.md` and `data/edition.json` (returns `400` if `live=true` without `LLM_API_KEY`).
- `GET /editions/latest` : Latest saved edition in CMS-ready JSON (`404` if empty).
- `GET /editions/latest.md` : Latest saved edition as `text/markdown` (`404` if empty).
- **Aliases:** `GET /api/digest/latest`, `GET /api/runs`, and `POST /api/runs` remain available as aliases.

## Mock vs Live Mode

- **Mock mode (default):** Runs without an API key using `MockLLM`. Every mock edition displays a visible `"Mock data, not real extraction"` banner in HTML and Markdown and sets `"mode": "mock"` in all JSON payloads.
- **Live mode:** Enabled via `--live` or `{"live": true}` when `LLM_API_KEY` is configured. Runs against `OpenAICompatClient` (`mode="live"`, recording the active model name).
- **Sample files:** `examples/edition.md` and `examples/edition.json` were generated in live mode. `clusters_sample.json` and `snapshot_sample.json` come from a live ingestion run.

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

- **Observed sizing (`DECISIONS.md`):** Prefiltering kept 54 of 69 snapshot clusters (`~61k` input / `~21.6k` output estimated tokens); a 5-cluster live smoke run used `~2,050` tokens/call (`~$0.0024` total) with zero retries.
- **Token budget:** At about 2,050 tokens per call, a full 54-cluster live run is roughly 110k tokens, so it can reach the default `LLM_MAX_TOKENS_PER_RUN` cap and finish with `status="partial"`. This is intended behavior; raise the cap or use `--limit` as needed.
- **Prefilter & roundup guard:** The 7-day / 100-char prefilter and substring roundup rule (`"daily"`, `";"`, etc.) intentionally trade minor headline edge cases to reduce LLM spend and block roundup chaining. See [DECISIONS.md](DECISIONS.md) for the full architectural log.
- **Startups Hiring:** Current RSS/blog feeds do not include job postings, so this section is expected to be mostly empty and renders `"No qualifying items this edition."`

## Known limitations

- **Same-outlet deduplication:** Articles from the same outlet about the same event are not merged by text similarity (only identical normalized URLs merge).
- **Amount bonus scope:** The deduplication amount bonus counts any matching money figure appearing in the article text.
- **Grounding checks presence, not support.** Verification confirms that the evidence quote, amount, names, investors and URLs appear in the source text. It does not confirm that the quote actually supports the claim (a real sentence about a different round would pass).
- **No cross-source conflict handling.** If two sources report different amounts for one event, they are not reconciled or flagged as a conflict.
- **Flagged stories are shown, not withheld.** They carry a `Needs review` badge and a ranking penalty.
- **Token estimates are a lower bound.** The dry run predicts about 83k tokens for the 54 kept clusters; the observed live average was about 2,050 tokens per call.
- **Short RSS summaries** limit what the verifier can check for some funding stories.
- **Off-topic items can survive the prefilter.** Relevance is decided by the LLM, so some calls are spent on non-startup stories.
- **Re-running the pipeline calls the LLM again** for clusters it has already processed; there is no content-hash cache yet.

## Future work

- Check evidence against the article at the cited URL, not the whole cluster text.
- Require amounts and investors to appear inside the evidence quote, with an investment-relation cue.
- Detect conflicting values across sources and keep both.
- Optional NLI check on flagged items.
- A job-postings source for Startups Hiring.
- Content-hash cache to skip unchanged clusters.