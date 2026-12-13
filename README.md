# AI News Digest

Evidence-first tech and startup news pipeline built for the 2-a-hiring AI Engineer trial. It collects news from four sources, merges duplicate stories, extracts structured items with an LLM, checks every claim against the source text, and serves the latest edition through FastAPI and SQLite.

Demo video: https://youtu.be/oJoxU5wTK0o

The design rule: **the LLM understands the text, plain code verifies it.** Verification only flags problems; it never edits the model's output.

## Overview

- **Sources:** TechCrunch Startups, Inc42 and YourStory (RSS), plus the Y Combinator blog (HTML listing and article pages, text extracted with `trafilatura`).
- **Sections:** Fundraising, Talent and Leadership Moves, Startups Hiring, Company Spotlight (strict Pydantic schemas, discriminated on `section`).
- **Outputs:** `edition.md`, `edition.json`, a SQLite run store, a dark-mode HTML page and JSON endpoints.
- **Tested offline:** 99 tests run with no API key and no network (saved RSS/HTML fixtures and a mocked LLM).

## Pipeline

1. **Ingest** (`app/connectors/`, `app/pipeline/ingest.py`): up to 25 items per source; shared downloader with a 10s timeout and 3 attempts on timeouts and 5xx; a failing source is logged and skipped.
2. **Dedup** (`app/processing/`): normalize URLs (tracking parameters removed), then cluster with TF-IDF cosine similarity on title plus the first 1000 characters, fitted on the whole batch. Threshold 0.55, +0.15 for a shared money amount, +0.25 title boost (title overlap >= 0.30 and base >= 0.30), union-find grouping. Roundup posts never merge, and **two articles from the same outlet never merge** (D55).
3. **Prefilter** (`app/prefilter.py`): drop roundups, items under 100 characters (title plus text) and stories older than 168 hours; undated stories are kept.
4. **Extract** (`app/llm/`): one LLM call per kept cluster, temperature 0, JSON mode. Article text is wrapped in `<article_content>` tags and treated as untrusted data. Output is validated against the schema and the cluster's own URLs; one retry feeds the validation error back to the model.
5. **Verify** (`app/verify.py`): source URLs belong to the cluster, the verbatim `evidence_span` appears in the text, amounts, company, person and investor names are found in the source. Any failure sets `needs_review` with a reason.
6. **Rank** (`app/rank.py`): `2.0 * sources + 3.0 * exp(-age_h / 48) + category weight - 1.5 if flagged`, top 5 per section. Company Spotlight needs 2 or more sources (D56).
7. **Store** (`app/storage/db.py`): runs and items in SQLite with idempotent upserts.
8. **Serve** (`app/digest.py`, `app/api/main.py`): Markdown and JSON editions, HTML page, API.

## Quickstart (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env                    # add LLM_API_KEY only for live runs
python -m pytest -q                            # offline, no key needed
python -m scripts.dry_run_extract              # token and cost estimate, no LLM calls
python -m app.pipeline.run                     # mock edition saved to data/digest.db
python -m app.pipeline.run --live --limit 5    # live extraction (needs LLM_API_KEY)
python -m app.digest --out examples            # export latest run to edition.md and edition.json
python -m uvicorn app.api.main:app --reload    # UI at http://127.0.0.1:8000/  docs at /docs
```

Notes: `scripts.dry_run_extract` reads `data/snapshot.json` when present, otherwise the committed `examples/snapshot_sample.json` with a pinned clock. Set `$env:PYTHONUTF8 = "1"` before piping script output on Windows. `python -m app.digest --out examples` overwrites the committed sample, so use another folder for experiments.

## API

- `GET /` HTML edition with mode badge, run stats and `Needs review` badges.
- `POST /editions/generate` optional JSON body `{"live": false, "limit": null}` (also accepted as query parameters). Runs the pipeline, saves the run, writes `data/edition.md` and `data/edition.json`. `limit` of 0 or `null` means no limit; a live request without a limit defaults to 10 clusters; `live=true` without `LLM_API_KEY` returns 400.
- `GET /editions/latest` latest edition JSON (404 when none exists).
- `GET /editions/latest.md` latest edition as `text/markdown`.
- Aliases: `GET /api/digest/latest`, `GET /api/runs`, `POST /api/runs`.

## Mock vs live mode

- **Mock** runs the full pipeline with a stub LLM and needs no key. It exists to exercise the pipeline and API offline, so its editions can be sparse or empty. Every mock edition shows "Mock data, not real extraction" and `"mode": "mock"` in JSON.
- **Live** runs against an OpenAI-compatible endpoint (Groq, `openai/gpt-oss-20b`) and records the model name. The files in `examples/edition.*` come from a live run.

## Configuration (`app/config.py`, matching `.env.example`)

| Variable | Default | Meaning |
| --- | --- | --- |
| DB_PATH | data/digest.db | SQLite file |
| LLM_PROVIDER | groq | provider label |
| LLM_BASE_URL | https://api.groq.com/openai/v1 | OpenAI-compatible base URL |
| LLM_MODEL | openai/gpt-oss-20b | model name |
| LLM_API_KEY | (empty) | required for live runs |
| LLM_TPM_LIMIT | 8000 | sliding-window tokens-per-minute throttle |
| LLM_MAX_TOKENS_PER_RUN | 100000 | per-run token budget |

## Reliability and cost control

- Token throttle plus `Retry-After` handling for 429; connection errors and timeouts retry 3 times (2s, 4s).
- After 5 consecutive provider failures the run stops (`stop_reason = provider_unreachable`) and records how many clusters were skipped.
- A run is `completed` only with zero extraction failures and no early stop; otherwise `partial`. Failures, skips and the stop reason appear in the page, Markdown and JSON.
- When the token budget is reached the run ends as `partial`.

## Committed sample (`examples/`, live run on 2026-12-12)

Status `partial`: 73 items fetched, 68 clusters, 8 items published (5 Fundraising, 3 Talent moves; Hiring and Spotlight empty), 24 clusters judged irrelevant, 4 flagged by the verifier, 1 cluster failed extraction after the single retry, 0 skipped, 10 retries, estimated cost about $0.024 from the configured token prices (approximate). Flag counts are taken before the top-5 per-section cap, so the Markdown can list fewer flagged items than `items_flagged`.

## Known limitations

- The verifier proves that a quote, amount or name exists in the source, not that the quote supports the claim.
- Conflicting figures across sources are not detected.
- Flagged stories are published with a badge and a ranking penalty, not withheld.
- Startups Hiring is mostly empty: none of the sources publish job postings.
- Articles from the same outlet about one event are not merged; the amount bonus counts any matching figure in the text; roundup rules also catch some normal headlines (semicolons, the word "daily").
- A single-source Company Spotlight item is dropped, not reclassified.
- Short RSS summaries limit what can be verified; some off-topic items pass the prefilter and rely on the LLM's relevance decision.
- The local throttle underestimates the provider's token accounting, so 429s still happen and are absorbed by backoff. Groq sometimes rejects its own JSON with HTTP 400; the single retry usually fixes it. Per-cluster failure reasons are not stored.
- No content-hash cache: a rerun calls the LLM again for every kept cluster. The dry-run estimate is a lower bound.
- Dedup was tuned on a small number of live duplicates from a few days of data.
- Tested on Python 3.14 only.

## Future work

Check evidence against the cited article only; an NLI check for paraphrased claims; cross-source conflict detection; a job-postings source; a content-hash cache; average-link clustering to limit chaining; a 48-hour merge window; CI running the offline tests.

See [DECISIONS.md](DECISIONS.md) for the full decision log and the live-data evidence behind each choice.
