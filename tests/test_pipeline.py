from datetime import datetime, timedelta, timezone

from app.config import MAX_ITEMS_PER_SOURCE
from app.connectors.base import Connector
from app.models import RawItem
from app.pipeline import run_ingestion

FETCHED = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def _item(
    title: str,
    url: str,
    source_name: str,
    clean_text: str = "Article body text.",
    published_at: datetime | None = None,
) -> RawItem:
    return RawItem(
        title=title,
        url=url,
        source_name=source_name,
        clean_text=clean_text,
        fetched_at=FETCHED,
        published_at=published_at,
    )


class FakeConnector(Connector):
    def __init__(self, source_name: str, items: list[RawItem]) -> None:
        self.source_name = source_name
        self._items = items

    def fetch(self) -> list[RawItem]:
        return list(self._items)


class FailingConnector(Connector):
    def __init__(self, source_name: str) -> None:
        self.source_name = source_name

    def fetch(self) -> list[RawItem]:
        raise RuntimeError("simulated network outage")


def test_pipeline_skips_failing_and_empty_connectors() -> None:
    items = [
        _item("Acme AI Raises $10M", "https://a.example/acme", "Feed A"),
        _item("Beta Cloud Launches SDK", "https://a.example/beta", "Feed A"),
    ]
    connectors = [
        FakeConnector("Feed A", items),
        FailingConnector("Broken Feed"),
        FakeConnector("Empty Feed", []),
    ]

    clusters, stats, counts = run_ingestion(connectors)
    assert counts == {"Feed A": 2, "Broken Feed": 0, "Empty Feed": 0}
    assert stats.items_fetched == 2
    assert stats.clusters == 2
    assert stats.duplicates_merged == 0
    assert len(clusters) == 2


def test_pipeline_merges_duplicates_across_fake_connectors() -> None:
    feed_a = FakeConnector(
        "Feed A",
        [
            _item(
                "Acme Robotics raises $10M Series A",
                "https://feed-a.example/acme-round?utm_source=rss",
                "Feed A",
                clean_text="Acme Robotics closed a $10M Series A funding round led by Sequoia Capital.",
            )
        ],
    )
    feed_b = FakeConnector(
        "Feed B",
        [
            _item(
                "Sequoia backs Acme Robotics with 10 million investment",
                "https://feed-b.example/acme-deal",
                "Feed B",
                clean_text="Acme Robotics secured 10 million in Series A funding from Sequoia Capital.",
            )
        ],
    )

    clusters, stats, counts = run_ingestion([feed_a, feed_b])
    assert counts == {"Feed A": 1, "Feed B": 1}
    assert stats.items_fetched == 2
    assert stats.clusters == 1
    assert stats.duplicates_merged == 1
    assert len(clusters[0].source_urls) == 2


def test_pipeline_respects_max_items_per_source_newest_first() -> None:
    base = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    dated = [
        _item(
            f"Company{i} launches product{i}",
            f"https://example.com/d/{i}",
            "Big Feed",
            clean_text=f"Unique engineering update number {i} covering module_{i} architecture.",
            published_at=base + timedelta(hours=i),
        )
        for i in range(30)
    ]
    undated = [_item("Undated post", "https://example.com/u/1", "Big Feed", clean_text="Misc note.", published_at=None)]
    connector = FakeConnector("Big Feed", undated + dated)

    clusters, stats, counts = run_ingestion([connector])
    assert counts == {"Big Feed": MAX_ITEMS_PER_SOURCE}
    assert stats.items_fetched == MAX_ITEMS_PER_SOURCE
    kept_titles = {it.title for c in clusters for it in c.items}
    # 25 newest dated items (5..29) kept; 0..4 and undated item dropped.
    assert "Company29 launches product29" in kept_titles
    assert "Company5 launches product5" in kept_titles
    assert "Company4 launches product4" not in kept_titles
    assert "Undated post" not in kept_titles
