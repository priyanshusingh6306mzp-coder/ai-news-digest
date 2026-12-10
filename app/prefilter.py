from datetime import datetime, timedelta

from app.config import PREFILTER_MAX_AGE_HOURS, PREFILTER_MIN_CHARS
from app.models import StoryCluster
from app.processing.dedup import is_roundup


def prefilter(
    clusters: list[StoryCluster],
    now: datetime,
    max_age_hours: int = PREFILTER_MAX_AGE_HOURS,
    min_chars: int = PREFILTER_MIN_CHARS,
) -> tuple[list[StoryCluster], list[tuple[StoryCluster, str]]]:
    """Drop roundups, short items, and stale stories; return (kept, [(cluster, reason), ...])."""
    cutoff = now - timedelta(hours=max_age_hours)
    kept: list[StoryCluster] = []
    dropped: list[tuple[StoryCluster, str]] = []

    for cluster in clusters:
        primary = cluster.primary_item
        # Include the title so concise RSS funding summaries still pass length checks.
        text_len = len(f"{primary.title} {primary.clean_text}".strip())
        if is_roundup(primary):
            dropped.append((cluster, "roundup"))
        elif text_len < min_chars:
            dropped.append((cluster, "too short"))
        elif cluster.published_at is not None and cluster.published_at < cutoff:
            dropped.append((cluster, "too old"))
        else:
            kept.append(cluster)

    return kept, dropped
