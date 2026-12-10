from datetime import datetime, timedelta, timezone

from app.models import RawItem, StoryCluster
from app.prefilter import prefilter

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def _cluster(cid: str, text_len: int, published_at: datetime | None) -> StoryCluster:
    item = RawItem(
        title=f"Title {cid}",
        url=f"https://example.com/{cid}",
        source_name="Test",
        clean_text="x" * text_len,
        fetched_at=NOW,
        published_at=published_at,
    )
    return StoryCluster(
        cluster_id=cid,
        primary_item=item,
        items=[item],
        source_urls=[item.url],
        published_at=published_at,
    )


def test_prefilter_drops_short_and_old_keeps_recent_and_undated() -> None:
    short = _cluster("short", 199, NOW - timedelta(hours=1))
    old = _cluster("old", 300, NOW - timedelta(hours=73))
    recent = _cluster("recent", 250, NOW - timedelta(hours=24))
    undated = _cluster("undated", 250, None)

    kept, dropped = prefilter([short, old, recent, undated], now=NOW)
    assert [c.cluster_id for c in kept] == ["recent", "undated"]
    assert dropped == 2


def test_prefilter_is_deterministic_for_fixed_now() -> None:
    borderline = _cluster("edge", 250, NOW - timedelta(hours=72))
    kept1, dropped1 = prefilter([borderline], now=NOW)
    kept2, dropped2 = prefilter([borderline], now=NOW)
    assert kept1 == kept2
    assert dropped1 == dropped2 == 0
