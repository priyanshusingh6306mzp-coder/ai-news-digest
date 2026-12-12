from datetime import datetime
import logging

from pydantic import BaseModel

from app.config import CONSECUTIVE_FAILURE_LIMIT, LLM_MAX_TOKENS_PER_RUN, SPOTLIGHT_MIN_SOURCES
from app.llm.base import LLMClient
from app.llm.extract import run_extraction
from app.llm.prompts import SYSTEM_PROMPT, build_user_message
from app.models import RunStats, StoryCluster, UTCDatetime
from app.prefilter import prefilter
from app.processing.urls import normalize_url
from app.schemas import StoryItem
from app.verify import verify_item

logger = logging.getLogger(__name__)


class ExtractedStory(BaseModel):
    cluster_id: str
    item: StoryItem
    published_at: UTCDatetime | None = None
    source_count: int
    score: float = 0.0


def extract_all(
    clusters: list[StoryCluster],
    client: LLMClient,
    now: datetime,
    max_tokens_per_run: int | None = None,
    limit: int | None = None,
) -> tuple[list[ExtractedStory], RunStats]:
    """Prefilter clusters, run LLM extraction + verification, and collect RunStats."""
    budget = LLM_MAX_TOKENS_PER_RUN if max_tokens_per_run is None else max_tokens_per_run
    kept, dropped = prefilter(clusters, now=now)
    # clusters_prefiltered tracks the count dropped before LLM extraction.
    stats = RunStats(clusters=len(clusters), clusters_prefiltered=len(dropped))
    effective_limit = limit if (limit is not None and limit > 0) else None
    if effective_limit is not None:
        kept = kept[:effective_limit]
    stories: list[ExtractedStory] = []
    consecutive_provider_failures = 0

    for idx, cluster in enumerate(kept):
        if budget is not None and (stats.llm_input_tokens + stats.llm_output_tokens) >= budget:
            logger.warning("Token budget exhausted (%d >= %d); stopping extraction loop.", stats.llm_input_tokens + stats.llm_output_tokens, budget)
            stats.budget_exhausted = True
            stats.stop_reason = "budget_exhausted"
            stats.clusters_skipped = len(kept) - idx
            break
        try:
            allowed_urls = list(dict.fromkeys(normalize_url(u) for u in cluster.source_urls))
            user_message = build_user_message(cluster)
            result, usage = run_extraction(client, SYSTEM_PROMPT, user_message, allowed_urls)

            stats.llm_calls += usage.calls
            stats.llm_retries += usage.retries
            stats.llm_input_tokens += usage.input_tokens
            stats.llm_output_tokens += usage.output_tokens
            stats.llm_latency_seconds += usage.latency_seconds
            stats.estimated_cost_usd += usage.estimated_cost_usd

            if result is None:
                stats.extraction_failures += 1
                if usage.provider_failed:
                    consecutive_provider_failures += 1
                    if consecutive_provider_failures >= CONSECUTIVE_FAILURE_LIMIT:
                        stats.stop_reason = "provider_unreachable"
                        stats.clusters_skipped = len(kept) - (idx + 1)
                        logger.warning(
                            "Circuit breaker tripped after %d consecutive provider failures; skipped=%d",
                            consecutive_provider_failures,
                            stats.clusters_skipped,
                        )
                        break
                continue
            consecutive_provider_failures = 0
            if not result.relevant or result.item is None:
                stats.items_irrelevant += 1
                continue
            if result.item.section == "spotlight" and len(allowed_urls) < SPOTLIGHT_MIN_SOURCES:
                # Spotlight is reserved for multi-source stories; drop single-source outputs before publishing.
                stats.items_irrelevant += 1
                stats.spotlight_dropped += 1
                continue

            verified = verify_item(result.item, cluster)
            if verified.needs_review:
                stats.items_flagged += 1

            stories.append(
                ExtractedStory(
                    cluster_id=cluster.cluster_id,
                    item=verified,
                    published_at=cluster.published_at,
                    source_count=len(allowed_urls),
                )
            )
        except Exception as exc:
            logger.warning("Unexpected error extracting cluster %s: %s", cluster.cluster_id, exc)
            stats.extraction_failures += 1

    return stories, stats
