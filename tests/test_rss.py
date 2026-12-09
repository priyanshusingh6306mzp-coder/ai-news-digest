from datetime import datetime, timezone
from pathlib import Path

from app.connectors.rss import RSSConnector

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_rss.xml"


def test_rss_parse_fixture() -> None:
    connector = RSSConnector(source_name="Example Tech", feed_url="https://example.com/rss.xml")
    xml_bytes = FIXTURE_PATH.read_bytes()

    items = connector.parse(xml_bytes)

    # 5 entries in fixture, 1 missing link -> 4 valid items expected.
    assert len(items) == 4
    assert all(item.source_name == "Example Tech" for item in items)
    assert all(item.fetched_at.tzinfo == timezone.utc for item in items)
    assert len({item.fetched_at for item in items}) == 1

    titles = [item.title for item in items]
    assert "Malformed Entry Without Link" not in titles

    normal_item = items[0]
    assert normal_item.title == "Acme AI Raises $20M Series A"
    assert normal_item.url == "https://example.com/news/acme-series-a"
    assert normal_item.published_at == datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)
    assert normal_item.clean_text == "Acme AI announced a $20M Series A led by Benchmark."

    html_item = items[1]
    assert "<p>" not in html_item.clean_text
    assert "<strong>" not in html_item.clean_text
    assert "tracking_noise" not in html_item.clean_text
    assert "display: none" not in html_item.clean_text
    assert html_item.clean_text == (
        "Beta Labs released a new open-weights model today. Benchmarks show strong coding performance."
    )

    undated_item = items[2]
    assert undated_item.title == "Undated Startup Engineering Post"
    assert undated_item.published_at is None

    utm_item = items[3]
    # Connector must preserve raw URLs; tracking param stripping happens in dedup.
    assert utm_item.url == "https://example.com/news/gamma-hiring?utm_source=newsletter&utm_medium=email"
