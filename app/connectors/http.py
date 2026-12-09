import logging
import time

import httpx

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3
_BACKOFF_SECONDS = 0.5
_USER_AGENT = "AINewsDigestBot/0.1 (+https://github.com/ai-news-digest)"


def fetch_bytes(url: str) -> bytes | None:
    """Download URL bytes with retries on timeouts and 5xx; return None on failure."""
    headers = {"User-Agent": _USER_AGENT}
    for attempt in range(_MAX_ATTEMPTS):
        try:
            response = httpx.get(
                url,
                headers=headers,
                timeout=10.0,
                follow_redirects=True,
            )
            response.raise_for_status()
            return response.content
        except httpx.TimeoutException as exc:
            logger.warning("Timeout fetching %s (attempt %d): %s", url, attempt + 1, exc)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            logger.warning("HTTP %d fetching %s (attempt %d)", status, url, attempt + 1)
            # 4xx errors will not succeed on retry.
            if status < 500:
                return None
        except httpx.HTTPError as exc:
            # Do not retry connection refused, DNS, or transport-level errors.
            logger.warning("Request error fetching %s: %s", url, exc)
            return None

        if attempt < _MAX_ATTEMPTS - 1:
            time.sleep(_BACKOFF_SECONDS * (2**attempt))

    logger.warning("All %d attempts failed for %s; returning None", _MAX_ATTEMPTS, url)
    return None
