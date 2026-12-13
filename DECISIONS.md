# Decisions

Running log of what was built and why. Each entry feeds the README and the demo. Status: all three days complete.

## Sources
- TechCrunch Startups, Inc42, YourStory (RSS) and the Y Combinator blog (HTML).
- Entrackr was tried and dropped: its feed returned 0 entries.

## Setup and planning
- **D1:** AI Engineer track. It matches my skills (LLMs, grounding, FastAPI, Pydantic) and the spec's focus on schema design and reliability.
- **D2:** Stack: Python, FastAPI, Pydantic v2, httpx, feedparser, BeautifulSoup, trafilatura, scikit-learn, SQLite, pytest, Jinja2. Small and explainable line by line.
- **D3:** The LLM sits behind an interface with a MockLLM for tests, so tests run without a key.
- **D4:** Day 1 models were only RawItem, StoryCluster and RunStats; the section schemas were built on Day 2 together with the prompt.
- **D5:** `published_at` is optional: feeds omit or corrupt dates, and a missing date is stored as None, never invented.
- **D6:** All datetimes are timezone-aware UTC; a validator rejects naive datetimes. Date-only values (YC) become midnight UTC.
- **D7:** `parse()` is separate from `fetch()`, so tests run on saved fixtures with no network.
- **D8:** Retries only on timeouts and 5xx (shared helper, D23). 4xx returns immediately. One failing feed never aborts a run.
- **D9:** Malformed entries (no title or link) are skipped with a log line.
- **D10:** URL normalization lives in dedup, not in connectors (see D22).
- **D11:** Deduplicate before calling the LLM: fewer calls, lower cost, one extraction per event.
- **D12:** The first dedup design (TF-IDF, a bonus, union-find, threshold 0.55) was revised on live data, see D20, D28, D29, D55.
- **D13:** trafilatura for HTML text extraction (D24).
- **D14:** Scraped text is wrapped in `<article_content>` tags and the prompt says it is untrusted data (implemented, D41).
- **D15:** Every extracted item carries a verbatim `evidence_span` that code checks against the source text (implemented, D40).
- **D16:** Skipped on purpose: NLI/HHEM models, vector databases, LangChain, MinHash/LSH, the Instructor library, multi-agent frameworks. They are out of scope, built for a scale this project does not have, or harder to explain line by line.
- **D17:** Working method per module: predict, generate with an AI coding tool, explain, break it, test, log. Small files, one commit per module.
- **D18:** Developed and tested on Python 3.14 only. A run on 3.12 was planned but not done.

## Deduplication
- **D19:** Union-find grouping: transitive and independent of input order. Known risk: chaining through a borderline item. Seen live: a multi-topic roundup bridged unrelated stories (fixed by D27).
- **D20:** Scoring: TF-IDF cosine on title plus the first 1000 characters, fitted on the whole batch, plus an amount bonus (D28) and a gated title boost (D29), capped at 1.0, threshold 0.55; same-outlet pairs score 0 (D55).
- **D21:** Synthetic tests could not calibrate the threshold: 0.9 split a true pair and 0.2 passed everything because the fixtures were too easy. Final values came from live data (D26 to D29, D55).
- **D22:** URLs are normalized inside dedup so raw items stay unmodified at collection time.
- **D26:** Tuning must use batch scores. Scoring a pair alone printed 0.5282 for a pair that clustering had merged, because IDF depends on the corpus. `pairwise_scores` is the single scoring path, and `data/snapshot.json` makes tuning reproducible.
- **D27:** Roundup posts never merge (titles containing roundup, round-up, daily, weekly, newsletter, "& more", "news and updates", "top stories", or a semicolon). Long multi-topic text has a high similarity with many unrelated articles. Limitation: some normal headlines match the rule.
- **D28:** The shared-entity bonus was removed: on live data it fired on every candidate pair, because generic words like Cr, Shares and IPO counted as shared entities. The amount bonus (+0.15 for a shared normalized money amount) stays: it fired only on true duplicates.
- **D29:** Title boost +0.25 when title overlap (Jaccard, stop words removed) >= 0.30 and the base score >= 0.30. It rescued a true pair (Swiggy/Instamart) without merging a false one.
- **D30:** Titles are whitespace-normalized in both connectors (a live title contained a newline).
- **D55:** Two articles from the same outlet never merge (identical normalized URLs still do). On Dec 11 a fresh run had `merged=8`, four of them false: four different IPO subscription updates from Inc42's template and the Meesho and Groww bulk-deal posts. Every false merge seen was same-outlet, and every true one was cross-outlet. After the rule, `merged=4`, all true duplicates (ZFunds, Navi, TBX, Ninjacart). Trade-off: same-outlet articles about one event stay separate.

## Connectors and ingestion
- **D23:** Shared download helper: timeout 10s, follow redirects, custom User-Agent, 3 attempts with backoff on timeouts and 5xx, immediate None on 4xx and connection errors.
- **D24:** trafilatura (no comments, no tables) for article text and metadata; pages under 200 characters are dropped. YC links use an include filter (`/blog/`) plus an exclude list (author, tag, content, jobs, startup-school) and image links are dropped.
- **D25:** Date-only metadata is normalized to midnight UTC so dates compare across connectors.
- **D31:** Each connector runs in try/except and a failure is skipped. Each source is capped at 25 items, newest first, before clustering.

## Extraction, verification and ranking
- **D32:** Prefilter before the LLM (implemented, see D42 and D45).
- **D33:** A validator checks that every source URL belongs to the cluster (implemented through D37).
- **D34:** Ranking formula in the README (implemented, see D44).
- **D35:** A 48-hour merge window was considered and is not implemented.
- **D36:** A CI workflow was considered and is not implemented; the offline tests run locally.
- **D37:** Four section schemas under a discriminated union on `section`. `ExtractionResult` has a `relevant` flag and an item exists only when the story is relevant, so off-topic stories get a clean exit.
- **D38:** One retry that feeds the validation error back to the model. A second failure, or a provider exception, skips the cluster and counts a failure; it never crashes the run.
- **D39:** `evidence_span` needs at least 15 characters, `confidence` is bounded 0 to 1, and unknown fields are rejected. Found by a break-it check: an empty quote would pass any substring test.
- **D40:** Grounding is plain code that only flags and never edits: source URLs in the cluster, the evidence quote in the text, the amount matching a normalized amount in the text, company, person and investor names on word boundaries. Known limit: it checks that the quote exists, not that it supports the claim.
- **D41:** The system prompt calls article text untrusted data inside `<article_content>` tags, and a closing tag inside the text is escaped, so a page cannot break out of its block.
- **D42:** The prefilter runs before any LLM call and takes `now` as a parameter, so tests are deterministic.
- **D43:** One failing cluster never stops the extraction loop; failures, irrelevant drops and flags are counted in RunStats.
- **D44:** Ranking = 2.0 per source + recency (3.0 at age zero, 48h half-life) + a category weight (fundraising 1.0, talent move 0.8, hiring 0.6, spotlight 0.5), minus 1.5 if flagged; top 5 per section. A story several outlets cover is likelier real and important.
- **D45:** The first prefilter dropped most short funding summaries and every YC post. Limits are now 100 characters (title included) and 7 days, and roundups are skipped before any LLM call. Live result: 54 of 69 clusters kept in that snapshot.
- **D46:** Known gap: no source provides job postings, so Startups Hiring is expected to be mostly empty.
- **D56:** Company Spotlight needs 2 or more sources, enforced in code. The first live sample had five single-source Spotlight items although the prompt said Spotlight is for multi-source stories. Limitation: a dropped item is not reclassified.

## Storage, API and reliability
- **D47:** Runs and items are stored in SQLite with idempotent upserts and a column migration for older database files.
- **D48:** A sliding-window token throttle (8000 per minute), `Retry-After` handling for 429, and a per-run token budget that ends the run as `partial`.
- **D49:** Every run records `mode` (live or mock) and the model. Mock editions show a banner so they cannot be mistaken for real extraction.
- **D50:** Spec routes `POST /editions/generate`, `GET /editions/latest` and `GET /editions/latest.md`; the original `/api` routes remain as aliases.
- **D51:** Connection errors and timeouts are retried 3 times (2s, 4s). After 5 consecutive provider failures the run stops with `stop_reason = provider_unreachable` and records how many clusters were skipped. Found when a live run produced about 30 connection errors in a row and was still saved as completed.
- **D52:** A run is `completed` only with zero extraction failures and no early stop, otherwise `partial`. The page, Markdown and JSON show failures, skips and the stop reason.
- **D53:** In live runs Groq's JSON mode returned HTTP 400 "Failed to validate JSON" several times. These are treated as model-output errors and handled by the single retry. A `null` for a list field is read as an empty list. Limitation: the detection matches the provider's message text, which can change.
- **D54:** A `limit` of 0 or `null` means no limit. Swagger's default body (`limit: 0`) once produced an empty edition saved as completed. A live request through the API defaults to 10 clusters, so one web request cannot start a 14-minute run.

## Evidence from live data
- Run 1 (3 sources, 53 items): the only merge was false (two different IPO updates); cause: generic shared words plus a constant entity bonus.
- Run 2 (YourStory added, 73 items): roundup posts bridged unrelated stories, and one true duplicate was missed.
- After D27 to D29: exactly 4 pairs merged, all true duplicates.
- Dec 11 fresh feeds: `merged=8` with four false merges from templated same-outlet posts; after D55 `merged=4`, all true. The same day, a Swagger run with `limit: 0` published nothing (D54).
- Dec 12 live Groq run (the committed sample): 73 items fetched, 68 clusters, 8 items published, 24 irrelevant, 4 flagged, 1 extraction failure after the retry, 0 skipped, 10 retries, status `partial`, estimated cost about $0.024.
- 99 tests pass offline, including regression tests built from real titles of Dec 11.

## Known limitations
- Constants were tuned on a small number of true duplicates from a few days of data, so they may be partly overfitted; the Swiggy merge sits just above the threshold.
- The amount bonus counts any matching figure in the text.
- The roundup rule also catches some normal headlines.
- Grounding checks presence, not support, and conflicts between sources are not detected.
- Flag counts in the stats are taken before the top-5 per-section cap.
- Per-cluster failure reasons are not stored.

## Review-call questions to be ready for
- Why does the verifier only flag and never edit values? What does it miss?
- How did you choose the threshold and the bonuses, and what did live data change?
- Why did the entity bonus fail, and why was the amount bonus kept?
- What is chaining, and how did the roundup and same-outlet rules address live examples?
- Why is a run `completed` only with zero extraction failures?
- What happens on a 429, at the token budget, or when the provider is unreachable?
- Why show flagged items with a badge instead of withholding them?
- What would you improve with more time?
