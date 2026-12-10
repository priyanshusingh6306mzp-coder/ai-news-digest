from datetime import datetime, timedelta

from app.models import StoryCluster


def prefilter(
    clusters: list[StoryCluster],
    now: datetime,
    max_age_hours: int = 72,
    min_chars: int = 200,
) -> tuple[list[StoryCluster], int]:
    """Filter out clusters that are too short or older than max_age_hours; keep undated clusters."""
    cutoff = now - timedelta(hours=max_age_hours)
    kept: list[StoryCluster] = []
    for cluster in clusters:
        if len(cluster.primary_item.clean_text.strip()) < min_chars:
            continue
        if cluster.published_at is not None and cluster.published_at < cutoff:
            continue
        kept.append(cluster)
    return kept, len(clusters) - len(kept)
