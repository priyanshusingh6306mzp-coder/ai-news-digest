from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.connectors.rss import RSSConnector
from app.models import RawItem

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_rss.xml"


@pytest.fixture
def parsed_items() -> list[RawItem]:
    connector = RSSConnector(source_name="Example Tech", feed_url="https://example.com/rss.xml")
    return connector.parse(FIXTURE_PATH.read_bytes())


def test_normal_entry_and_utc_timestamps(parsed_items: list[RawItem]) -> None:
    normal = parsed_items[0]
    assert normal.title == "Acme AI Raises $20M Series A"
    assert normal.url == "https://example.com/news/acme-series-a"
    assert normal.source_name == "Example Tech"
    assert normal.published_at == datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)
    assert normal.clean_text == "Acme AI announced a $20M Series A led by Benchmark."
    assert all(item.fetched_at.tzinfo == timezone.utc for item in parsed_items)
    assert len({item.fetched_at for item in parsed_items}) == 1


def test_html_and_script_tags_stripped(parsed_items: list[RawItem]) -> None:
    html_item = parsed_items[1]
    assert "<p>" not in html_item.clean_text
    assert "<strong>" not in html_item.clean_text
    assert "tracking_noise" not in html_item.clean_text
    assert "display: none" not in html_item.clean_text
    assert html_item.clean_text == (
        "Beta Labs released a new open-weights model today. Benchmarks show strong coding performance."
    )


def test_missing_date_is_none(parsed_items: list[RawItem]) -> None:
    undated = parsed_items[2]
    assert undated.title == "Undated Startup Engineering Post"
    assert undated.published_at is None


def test_malformed_entry_missing_link_skipped(parsed_items: list[RawItem]) -> None:
    # Fixture has 5 entries; 1 lacks a <link> and must be skipped.
    assert len(parsed_items) == 4
    assert "Malformed Entry Without Link" not in [item.title for item in parsed_items]


def test_utm_params_not_stripped_in_connector(parsed_items: list[RawItem]) -> None:
    utm_item = parsed_items[3]
    # Connector must preserve raw URLs; tracking param stripping happens in dedup.
    assert utm_item.url == "https://example.com/news/gamma-hiring?utm_source=newsletter&utm_medium=email"


def test_title_whitespace_and_newlines_collapsed() -> None:
    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel><item>
      <title>Razorpay gets leaner ahead of IPO;\n  AI   a key differentiator</title>
      <link>https://example.com/post</link><description>Body text.</description>
    </item></channel></rss>"""
    items = RSSConnector("Test", "https://example.com/rss").parse(xml)
    assert len(items) == 1
    assert items[0].title == "Razorpay gets leaner ahead of IPO; AI a key differentiator"
