from datetime import datetime, timedelta, timezone

from app.models import RawItem, StoryCluster
from app.prefilter import prefilter

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def _cluster(cid: str, title: str, clean_text: str, age_hours: float | None) -> StoryCluster:
    published_at = None if age_hours is None else NOW - timedelta(hours=age_hours)
    item = RawItem(
        title=title,
        url=f"https://example.com/{cid}",
        source_name="Test",
        clean_text=clean_text,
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


def test_prefilter_drops_short_old_and_roundups_keeps_undated() -> None:
    short = _cluster("short", "Hi", "Too short.", age_hours=1)
    old_10d = _cluster("old", "Old Startup Story", "x" * 150, age_hours=240)
    five_days = _cluster("5d", "Recent YC Essay", "x" * 150, age_hours=120)
    roundup = _cluster("ru", "Daily roundup: Tech news", "x" * 200, age_hours=1)
    undated = _cluster("undated", "Undated Story", "x" * 150, age_hours=None)

    kept, dropped = prefilter([short, old_10d, five_days, roundup, undated], now=NOW)
    assert [c.cluster_id for c in kept] == ["5d", "undated"]
    assert [(c.cluster_id, r) for c, r in dropped] == [
        ("short", "too short"),
        ("old", "too old"),
        ("ru", "roundup"),
    ]


def test_prefilter_counts_title_plus_text_for_concise_funding_summary() -> None:
    title = "Acme raises $10M Series A"  # 25 chars
    body = "Acme Robotics raised $10M in Series A funding led by Sequoia Capital for warehouse automation."  # 94 chars -> 120 combined
    concise = _cluster("concise", title, body, age_hours=2)

    kept, dropped = prefilter([concise], now=NOW)
    assert [c.cluster_id for c in kept] == ["concise"]
    assert dropped == []


def test_prefilter_is_deterministic_for_fixed_now() -> None:
    borderline = _cluster("edge", "Borderline Story", "x" * 150, age_hours=168)
    assert prefilter([borderline], now=NOW) == prefilter([borderline], now=NOW)
    assert len(prefilter([borderline], now=NOW)[0]) == 1
