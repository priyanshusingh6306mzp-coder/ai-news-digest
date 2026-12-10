from collections.abc import Sequence
import logging

from app.config import MAX_ITEMS_PER_SOURCE
from app.connectors.base import Connector
from app.models import RawItem, RunStats, StoryCluster
from app.processing.dedup import cluster_items

logger = logging.getLogger(__name__)


def run_ingestion(
    connectors: Sequence[Connector],
    max_items_per_source: int | None = None,
) -> tuple[list[StoryCluster], RunStats, dict[str, int]]:
    """Fetch from all connectors safely, cap per source, and cluster into StoryClusters."""
    limit = MAX_ITEMS_PER_SOURCE if max_items_per_source is None else max_items_per_source
    all_items: list[RawItem] = []
    source_counts: dict[str, int] = {}

    for connector in connectors:
        source_name = getattr(connector, "source_name", connector.__class__.__name__)
        try:
            fetched = connector.fetch()
        except Exception as exc:
            logger.warning("Connector %s failed: %s", source_name, exc)
            source_counts[source_name] = 0
            continue

        # Sort newest first with undated items last before capping per source.
        ordered = sorted(
            fetched,
            key=lambda it: (
                it.published_at is None,
                -it.published_at.timestamp() if it.published_at else 0.0,
            ),
        )
        kept = ordered[:limit]
        source_counts[source_name] = len(kept)
        all_items.extend(kept)

    clusters, stats = cluster_items(all_items)
    logger.info(
        "fetched=%d clusters=%d merged=%d",
        stats.items_fetched,
        stats.clusters,
        stats.duplicates_merged,
    )
    return clusters, stats, source_counts
