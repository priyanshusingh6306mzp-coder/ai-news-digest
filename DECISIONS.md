# Decisions


- **RSS Connector Retries:** Retry up to `_MAX_ATTEMPTS` with exponential backoff (`_BACKOFF_SECONDS * 2**attempt`) only on `httpx.TimeoutException` and `5xx` `HTTPStatusError`; return `[]` immediately without retrying on `4xx` responses or other `httpx.HTTPError`s (such as connection errors) so one failing feed never aborts a run.
- **D19:** Use union-find for clustering because grouping is transitive and independent of input order. Known risk: chaining across a borderline intermediate item. Future work: average-link clustering or a max cluster size.
- **D20:** Score pairs using TF-IDF cosine similarity plus a +0.15 bonus when items share a money amount or 2+ capitalized entity words (capped at 1.0), with a provisional SIMILARITY_THRESHOLD of 0.55.
- **D21:** Test evidence so far: paraphrase pair scores 0.5619 with bonus (0.4119 without), unrelated different-company pair scores 0.3522, threshold 0.9 splits the paraphrase pair, and 0.2 passes everything on a tiny synthetic set. Tune final values on live data in Module 2c using pair_score on true matches vs. near-misses.
- **D22:** Normalize URLs inside dedup.py (
ormalize_url), not inside connectors, so raw ingested items stay unmutated at collection time.
