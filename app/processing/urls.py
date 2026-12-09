from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

_TRACKING_PARAMS = {"fbclid", "gclid", "ref", "source", "mc_cid", "mc_eid"}


def _is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    return lowered.startswith("utm_") or lowered in _TRACKING_PARAMS


def normalize_url(url: str) -> str:
    """Normalize a URL for deduplication; return malformed inputs unchanged."""
    if not isinstance(url, str):
        return url
    try:
        parsed = urlparse(url)
        # Treat strings lacking a scheme or host as malformed and keep verbatim.
        if not parsed.scheme or not parsed.netloc:
            return url

        scheme = parsed.scheme.lower()
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]

        path = parsed.path.rstrip("/")
        kept_params = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=True)
            if not _is_tracking_param(k)
        ]
        # Sort remaining params so equivalent queries produce identical URLs.
        query = urlencode(sorted(kept_params), doseq=True)
        return urlunparse((scheme, netloc, path, parsed.params, query, ""))
    except Exception:
        return url
