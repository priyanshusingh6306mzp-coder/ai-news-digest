# AI Engineer Intern: 3-Day Trial Task

## Overview & Goal
Build an **Automated News Gathering & Digest Pipeline** that collects tech/startup news from multiple web sources, deduplicates stories, extracts structured summaries using an LLM, verifies facts against sources, and outputs a ready-to-publish website digest.

## Timebox & Technical Expectations
- Time commitment: 3 days (4-6 hours/day). Focus on system reliability, clean prompt/schema design, and overall output quality.
- Tech stack: Python (fastapi, pydantic, httpx, feedparser/beautifulsoup4). Use any LLM API you have access to (mocked in unit tests).

## Day 1: Multi-Source Ingestion & Deduplication
- **Fetch from 3+ sources:** modular connectors for at least 2 RSS/Atom feeds and 1 HTML news/blog page covering tech, startups, or hiring.
- **Clean text extraction:** parse each item into a clean record containing `title`, `url`, `published_at`, `source_name`, and `clean_text` (strip HTML tags, navbars, and ads).
- **Deduplicate stories:** normalize URLs (strip tracking parameters like `utm_*`) and group duplicate stories covering the same event (title/text similarity or embeddings) so multiple articles about the same event become 1 story cluster with multiple source links.

## Day 2: AI Extraction, Categorization & Fact Grounding
- **Structured extraction:** pass each story cluster to an LLM using strict structured output (JSON Schema / Pydantic) to classify it into one of 4 sections and extract fields:
  - **Fundraising:** company, round, amount, investors, summary
  - **Talent / Leadership Moves:** person, previous_role, new_role, summary
  - **Startups Hiring:** company, stage, notable_roles, apply_or_source_url
  - **Company Spotlight:** company, what_they_do, why_it_matters (for rich multi-source stories)
- **Anti-hallucination check:** every extracted item must include exact `source_urls`, plus a lightweight verification step (e.g., key numbers/names appear in the source text, or flag low-confidence items as `needs_review: true`).
- **Filter & rank:** drop irrelevant/off-topic articles and rank the top items by recency and signal quality.

## Day 3: Digest Builder, Publishing Endpoint & Tests
- **Generate the digest:**
  - `edition.md` (clean, readable newsletter/article format)
  - `edition.json` (structured payload ready for a website frontend/CMS)
- **Simple publishing API:** minimal local API (`POST /editions/generate` and `GET /editions/latest`) that runs or serves the latest draft edition stored in SQLite/JSON.
- **Tests & run summary:** tests using saved HTML/RSS fixtures and mocked LLM responses (testing deduplication, schema parsing, and grounding). Log basic run stats (items fetched, duplicates merged, items published, LLM token/cost estimate).

## Scope Guardrails
**Core focus (DO)**
- Clean prompt and schema design.
- Reliable parsing and graceful handling of missing fields.
- High-quality editorial output with accurate source links.

**Out of scope (DO NOT)**
- User authentication or multi-tenant authorization.
- Complex frontend (React/Next.js).
- External vector database clusters or distributed message queues.
- Complex multi-agent orchestration frameworks.

## Submission Checklist
- **Repository setup:** Git repo with a comprehensive `README.md` and `.env.example`.
- **Sample outputs:** sample generated `edition.md` and `edition.json` committed under `examples/`.
- **Test coverage:** passing test suite with mocked LLM/HTTP fixtures (executable without private API keys).
- **Video demo:** 3-5 minute screen recording demoing an end-to-end run and explaining your deduplication and grounding logic.

## Note for Candidates
You are welcome to use AI coding assistants, but you must thoroughly understand every line of code you submit. In the follow-up review call, you will be asked to explain your design choices, edge cases, and potential future improvements.
