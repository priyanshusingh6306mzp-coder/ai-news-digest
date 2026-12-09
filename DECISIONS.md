# Decisions


- **RSS Connector Retries:** Retry up to `_MAX_ATTEMPTS` with exponential backoff (`_BACKOFF_SECONDS * 2**attempt`) only on `httpx.TimeoutException` and `5xx` `HTTPStatusError`; return `[]` immediately without retrying on `4xx` responses or other `httpx.HTTPError`s (such as connection errors) so one failing feed never aborts a run.