from datetime import datetime
import math

from app.extraction_pipeline import ExtractedStory

SOURCE_WEIGHT = 2.0
RECENCY_MAX = 3.0
RECENCY_HALF_LIFE_HOURS = 48
CATEGORY_WEIGHT: dict[str, float] = {
    "fundraising": 1.0,
    "talent_move": 0.8,
    "hiring": 0.6,
    "spotlight": 0.5,
}
REVIEW_PENALTY = 1.5


def score_story(story: ExtractedStory, now: datetime) -> float:
    """Compute ranking score from source count, exponential recency decay, section, and review penalty."""
    if story.published_at is None:
        recency = 0.0
    else:
        # Clamp negative age (minor clock/timezone skew) so recency never exceeds RECENCY_MAX.
        age_hours = max(0.0, (now - story.published_at).total_seconds() / 3600.0)
        recency = RECENCY_MAX * math.exp(-age_hours / RECENCY_HALF_LIFE_HOURS)

    penalty = REVIEW_PENALTY if story.item.needs_review else 0.0
    return (
        SOURCE_WEIGHT * story.source_count
        + recency
        + CATEGORY_WEIGHT[story.item.section]
        - penalty
    )


def rank_stories(
    stories: list[ExtractedStory],
    now: datetime,
    top_n_per_section: int = 5,
) -> dict[str, list[ExtractedStory]]:
    """Score, group by section, sort deterministically, and keep top N per section."""
    grouped: dict[str, list[ExtractedStory]] = {section: [] for section in CATEGORY_WEIGHT}
    for story in stories:
        scored = story.model_copy(update={"score": score_story(story, now)})
        grouped[scored.item.section].append(scored)

    for section, bucket in grouped.items():
        # Break score ties by cluster_id so output is independent of input order.
        bucket.sort(key=lambda st: (-st.score, st.cluster_id))
        grouped[section] = bucket[:top_n_per_section]

    return grouped
