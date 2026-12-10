from datetime import datetime, timedelta, timezone
import random

import pytest

from app.extraction_pipeline import ExtractedStory
from app.rank import CATEGORY_WEIGHT, RECENCY_MAX, REVIEW_PENALTY, SOURCE_WEIGHT, rank_stories
from app.schemas import FundraisingItem, SpotlightItem

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def _story(
    cid: str,
    section: str = "fundraising",
    source_count: int = 1,
    age_hours: float | None = 2.0,
    needs_review: bool = False,
) -> ExtractedStory:
    published_at = None if age_hours is None else NOW - timedelta(hours=age_hours)
    url = f"https://example.com/{cid}"
    if section == "spotlight":
        item = SpotlightItem(
            section="spotlight", company=f"Co-{cid}", what_they_do="Builds tools.",
            why_it_matters="Fast adoption.", source_urls=[url],
            evidence_span="Builds tools with fast enterprise adoption.", confidence=0.9,
            needs_review=needs_review,
        )
    else:
        item = FundraisingItem(
            section="fundraising", company=f"Co-{cid}", summary="Raised funding.",
            source_urls=[url], evidence_span="Raised funding in a new venture round.",
            confidence=0.9, needs_review=needs_review,
        )
    return ExtractedStory(cluster_id=cid, item=item, published_at=published_at, source_count=source_count)


def test_multi_source_outranks_single_source_same_age() -> None:
    single = _story("c1", source_count=1, age_hours=4)
    multi = _story("c2", source_count=3, age_hours=4)
    ranked = rank_stories([single, multi], now=NOW)["fundraising"]
    assert [s.cluster_id for s in ranked] == ["c2", "c1"]
    assert ranked[0].score - ranked[1].score == pytest.approx(2 * SOURCE_WEIGHT)


def test_newer_story_outranks_older_with_same_source_count() -> None:
    older = _story("old", source_count=1, age_hours=48)
    newer = _story("new", source_count=1, age_hours=1)
    ranked = rank_stories([older, newer], now=NOW)["fundraising"]
    assert [s.cluster_id for s in ranked] == ["new", "old"]


def test_needs_review_story_is_penalized_below_clean_story() -> None:
    flagged = _story("flagged", source_count=1, age_hours=5, needs_review=True)
    clean = _story("clean", source_count=1, age_hours=5, needs_review=False)
    ranked = rank_stories([flagged, clean], now=NOW)["fundraising"]
    assert [s.cluster_id for s in ranked] == ["clean", "flagged"]
    assert ranked[0].score - ranked[1].score == pytest.approx(REVIEW_PENALTY)


def test_none_date_gets_zero_recency_without_crashing() -> None:
    undated = _story("undated", source_count=1, age_hours=None)
    fresh = _story("fresh", source_count=1, age_hours=0)
    ranked = rank_stories([undated, fresh], now=NOW)["fundraising"]
    assert [s.cluster_id for s in ranked] == ["fresh", "undated"]
    assert ranked[1].score == pytest.approx(SOURCE_WEIGHT + CATEGORY_WEIGHT["fundraising"])
    assert ranked[0].score - ranked[1].score == pytest.approx(RECENCY_MAX)


def test_top_n_all_four_sections_and_order_determinism() -> None:
    stories = [_story(f"f{i}", section="fundraising", age_hours=i) for i in range(7)]
    stories.append(_story("s1", section="spotlight", source_count=2, age_hours=3))

    ranked = rank_stories(stories, now=NOW, top_n_per_section=5)
    assert set(ranked.keys()) == {"fundraising", "talent_move", "hiring", "spotlight"}
    assert len(ranked["fundraising"]) == 5
    assert [s.cluster_id for s in ranked["fundraising"]] == ["f0", "f1", "f2", "f3", "f4"]
    assert [s.cluster_id for s in ranked["spotlight"]] == ["s1"]
    assert ranked["talent_move"] == []
    assert ranked["hiring"] == []

    # Same inputs shuffled with same now must produce the exact same order (including ties).
    tied = [_story("b", age_hours=5), _story("a", age_hours=5), *stories]
    shuffled = list(tied)
    random.Random(7).shuffle(shuffled)
    assert rank_stories(tied, now=NOW) == rank_stories(shuffled, now=NOW)
