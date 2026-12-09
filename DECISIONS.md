# Decisions

- **RSS Connector Retries:** Retry transient network errors, timeouts, and 5xx responses up to 3 times with short backoff; skip 4xx client errors immediately and return [] on failure so one dead source never aborts a digest run.
