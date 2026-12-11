# Decisions

Running log of what was built and why. Entries feed the README design section and the demo script.
Status: Day 1 (ingestion + deduplication) complete. Day 2 and Day 3 entries are marked "Planned" until built.

## Sources in use
- TechCrunch Startups (RSS), Inc42 (RSS), YourStory (RSS), YC Blog (HTML listing + article pages).
- Entrackr was tried and dropped: its feed returned 0 entries.

## Decision log

### Setup and planning
- **D1:** Chose the AI Engineer track. It matches my skills (LLMs, grounding, FastAPI, Pydantic) and the spec's focus on prompt/schema design and reliability.
- **D2:** Stack: Python, FastAPI, Pydantic v2, httpx, feedparser, BeautifulSoup, trafilatura, scikit-learn, SQLite, pytest. Small and easy to explain line by line.
- **D3:** The LLM will sit behind an interface with a MockLLM for tests, so tests run without API keys. (Planned, Day 2.)
- **D4:** Day 1 models only: RawItem, StoryCluster, RunStats. The four-section StoryItem union waits for Day 2, because schema and prompt should be designed together.
- **D5:** published_at is optional. Many feeds omit or corrupt dates; a missing date is stored as None and never invented.
- **D6:** All datetimes are timezone-aware UTC; a validator rejects naive datetimes. Mixing naive and aware values breaks sorting and recency ranking.
- **D7:** RSSConnector.parse(bytes) is separate from fetch(), so tests run on saved fixtures with no network.
- **D8:** RSS fetch retries only on timeouts and 5xx responses (3 attempts, exponential backoff). 4xx responses and connection errors return [] immediately. One failing feed must never abort a run. (The retry code now lives in the shared helper, see D23.)
- **D9:** Malformed entries (no title or link) are skipped with a log line, not raised.
- **D10:** See D22 (URL normalization lives in dedup, not in connectors).
- **D11:** Deduplicate before calling the LLM: fewer calls, lower cost, one extraction per event.
- **D12:** First dedup design was TF-IDF cosine with a bonus and union-find at threshold 0.55. It has since been revised, see D20, D28, D29.
- **D13:** Use trafilatura for HTML text extraction, see D24.
- **D14:** Scraped text will be wrapped in <article_content> tags and treated as untrusted data in the prompt, to defend against prompt injection. (Planned, Day 2.)
- **D15:** Every extracted item must carry a verbatim evidence_span, and code checks it appears in the source text. This is the main anti-hallucination check. (Planned, Day 2.)
- **D16:** Skipped on purpose: NLI/HHEM models, pgvector, LangChain, MinHash/LSH, Instructor, multi-agent frameworks. They are out of scope per the spec, built for scale this project does not have, or harder to explain line by line. Listed as future work in the README.
- **D17:** Working method per module: Predict, Generate (Antigravity), Explain, Break it, Test, Log. Files stay under about 150 lines; one commit per module.
- **D18:** Developing on Python 3.14.0. No install problems so far. Plan: also run the tests on Python 3.12 before submission and state both in the README.

### Deduplication (Module 2a and later tuning)
- **D19:** Use union-find for clustering because grouping is transitive and independent of input order. Known risk: chaining through a borderline item. Seen live: a multi-topic roundup post bridged unrelated stories into one cluster (fixed by D27). Future work: average-link clustering or a maximum cluster size.
- **D20:** Current scoring (supersedes the first version): TF-IDF cosine similarity on title + first 1000 characters, fitted on the whole batch, plus an amount bonus (D28) and a gated title boost (D29), capped at 1.0. SIMILARITY_THRESHOLD = 0.55. Merging uses union-find (D19).
- **D21:** Evidence from synthetic tests: the paraphrase pair scored 0.5619 with a bonus and 0.4119 without; an unrelated different-company pair scored 0.3522; threshold 0.9 split the paraphrase pair; threshold 0.2 passed everything because the fixtures were too easy. Conclusion: tiny hand-written data cannot calibrate a threshold, so final tuning was done on live data (D26 to D29).
- **D22:** Normalize URLs inside dedup.py (normalize_url), not in connectors, so raw ingested items stay unmodified at collection time.

### Connectors (Modules 1 and 2b)
- **D23:** Shared download helper in app/connectors/http.py: timeout 10s, follow redirects, custom User-Agent, up to 3 attempts with exponential backoff on timeouts and 5xx, immediate None on 4xx and connection errors. RSS and HTML connectors share the same network resilience.
- **D24:** Use trafilatura (no comments, no tables) for article text and metadata. Pages with under 200 characters of clean text are dropped. YC link discovery uses link_filter="/blog/" plus an exclude list (author, tag, content, jobs, startup-school); image and file links are always dropped. The 200-character floor is the second safety net against section pages.
- **D25:** Date-only metadata (such as YC blog dates) is normalized to midnight UTC (00:00:00+00:00) so all published_at values stay comparable across connectors.
- **D30:** Titles are whitespace-normalized in both connectors (found on live data: a YourStory title contained a newline).


### Ingestion run (Module 2c)
- **D31:** Each connector runs inside try/except; a failing connector is logged and skipped. Each source is capped at 25 items (newest first, None dates last) before clustering.
- **D26:** Tuning must use batch scores. pair_score on two items alone printed 0.5282 for a pair that clustering had merged, because IDF depends on the corpus. pairwise_scores is now the single scoring path for both clustering and tuning, and data/snapshot.json makes tuning reproducible on the same data.
- **D27:** Roundup posts never merge (titles containing roundup, round-up, daily, weekly, newsletter, "& more", "news and updates", "top stories" or a semicolon score 0.0). Reason: long multi-topic text has a high base similarity with many unrelated articles. Known limitation: normal headlines with a semicolon or the word "daily" are also treated as roundups. This can only prevent a merge, never create a wrong one.
- **D28:** The shared-entity bonus was removed: on live data it fired on every candidate pair because generic words such as Cr, Shares, IPO, AI and Partners counted as shared entities. The amount bonus (+0.15 for a shared normalized money amount) is kept: it fired only on true duplicates.
- **D29:** Title boost +0.25 when title word overlap (Jaccard, stop words removed) is at least 0.30 and the base score is at least 0.30. It rescued the Swiggy/Instamart duplicate without merging any false pair; the YC "10x Science" pair (title overlap 0.33, base 0.24) is correctly not boosted.

### Planned (not yet built)
- **D32 (Day 2):** Pre-filter before the LLM: drop clusters that are too old or have too little text. Set the limits from live data, because RSS summaries can be short.
- **D33 (Day 2):** Pydantic validator checks that every source_url returned by the LLM belongs to the cluster; on failure retry once with the error message, then set needs_review=true.
- **D34 (Day 2):** Ranking score = source count + recency decay + category weight; formula written in the README.
- **D35 (optional):** 48-hour merge window: do not merge stories published more than 48 hours apart; missing dates do not block a merge.
- **D36 (Day 3):** GitHub Actions workflow running pytest with no API keys.

 **D40:** 
   "Grounding is plain code that only flags, never edits: source URLs in the cluster, evidence quote in the text, amount matches a normalized amount in the text, names appear in the text. Known limit: it checks that the quote exists, not that the quote supports the claim."

## Evidence from live data (Day 1)
- Run 1 (3 sources, 53 items): 52 clusters; the only merge was a false one (two different IPO updates). Cause: generic shared words plus a constant entity bonus.
- Run 2 (YourStory added, 73 items): roundup posts bridged unrelated stories; one true duplicate (Swiggy/Instamart) scored 0.468 and was missed.
- After D27 to D29 (73 items): exactly 4 pairs merge, all true duplicates: PhonePe 0.876, Oolka 0.796, Curium 0.713, Swiggy/Instamart 0.568. The highest false pair scores 0.337.
- 40 tests pass, including real-pair regression tests built from saved snapshot data.

## Known limitations
-- Constants were tuned on 4 true duplicates from one day of data. Small sample, so possible overfitting. Re-run after a small feed refresh (73 items, same sources, no constants changed): same 4 merges, scores shifted by under 0.002, no new false merges, and the Swiggy merge is still the thinnest margin (0.5687 vs 0.55). A full re-check on a different day is still pending.

- The Swiggy merge sits only 0.018 above the threshold.
- The amount bonus matches amounts anywhere in the text, so two unrelated articles that both mention a round figure could get +0.15. Possible fix: match amounts only in the title or first paragraph.
- The semicolon and "daily" roundup rule also catches some normal headlines (see D27). The Swara vs PhonePe regression test passes because of this guard, not because of the scoring.
- Union-find chaining remains possible in principle (see D19).

## Review-call questions to be ready for
- Why is parse() separate from fetch()? Why is published_at optional?
- How did you choose the threshold and bonuses, and what evidence supports them? What breaks if the threshold is too low or too high?
- Why did the entity bonus fail on live data, and why was the amount bonus kept?
- What is chaining, and how did the roundup guard address a live example?
- How will the grounding check work, and what will it miss?
- What happens when a source is down or the LLM returns invalid JSON?
- What would you improve with more time?
- **D44:** Ranking = 2.0 per source + recency (3.0 at age zero, 48h half-life) + category weight, minus 1.5 if flagged. Multiple outlets covering a story is a stronger signal that it is real and important.
- **D45:** Tuned prefilter from live dry-run data to 100 characters (title included) and 7 days (168h), skipping roundups before any LLM call. Result: 54 of 69 clusters kept (~61k input tokens, ~21.6k output tokens per run).
- **D46:** Known gap: current sources do not include job postings, so the Startups Hiring section is expected to be mostly empty; render "No qualifying items this edition" and document this in the README.

- **D47:** Implemented OpenAICompatClient (pp/llm/openai_compat.py) using the openai SDK against Groq (https://api.groq.com/openai/v1, openai/gpt-oss-20b), with MockLLM remaining the default for offline tests.
- **D48:** Added a sliding-window TPM throttle (LLM_TPM_LIMIT=8000), 429 
etry-after handling, and a per-run token cap (LLM_MAX_TOKENS_PER_RUN=100000) recorded in RunStats.budget_exhausted.
- **D49:** Live 5-cluster smoke test validated zero retries/429s (TPM throttle paused 56.63s at 7709/8000), ~2,050 tokens/call (~.0024 for 5 calls), 2 irrelevant drops, 2 clean extractions (Puneet Kala, Oolka), and 1 verifier catch (Unacademy evidence not found in source).

- **D50:** Implemented SQLite persistence (pp/storage/db.py, DigestStore) using stdlib sqlite3 with PRAGMA foreign_keys = ON, contextlib.closing(...) (zero ResourceWarning on Python 3.14), atomic 
uns + digest_items tables, idempotent upserts (UNIQUE(run_id, cluster_id)), and status="partial" when udget_exhausted=True.

- **D51:** Wired end-to-end 
un_digest (pp/pipeline/run.py) and FastAPI + Jinja2 edition UI (pp/api/main.py, pp/api/templates/digest.html) backed by DigestStore. Default runs use MockLLM for safe, repeatable demos; --live / live=True uses OpenAICompatClient. Empty sections render "No qualifying items this edition".



D51: Connection errors and timeouts are retried up to 3 times with 2s and 4s backoff. After 5 consecutive provider failures the run stops with the reason provider_unreachable and records how many clusters were skipped. Found when a live run produced about 30 connection errors in a row and was still saved as completed.
D52: A run is completed only with zero extraction failures and no early stop, otherwise partial. The page, markdown and JSON show the failure count, the skipped count and the stop reason.
D53: In a live run Groq's JSON mode returned HTTP 400 "Failed to validate JSON" three times. These are treated as model-output errors and handled by the single retry. A model returning null for a list field is treated as an empty list. Limitation: the 400 detection matches the provider's message text, which can change.