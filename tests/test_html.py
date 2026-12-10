from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from app.connectors import html as html_mod
from app.connectors import http as http_mod
from app.connectors.html import HTMLConnector, extract_links, parse_article

FIXTURES = Path(__file__).parent / "fixtures"
YC_EXCLUDE = ("/blog/author/", "/blog/tag/", "/blog/content/", "/blog/jobs", "/blog/startup-school")


def test_extract_links_with_filter_and_exclude() -> None:
    listing_html = (FIXTURES / "listing.html").read_text(encoding="utf-8")
    links = extract_links(
        listing_html,
        base_url="https://www.ycombinator.com/blog",
        link_filter="/blog/",
        exclude=YC_EXCLUDE,
    )
    assert links == [
        "https://www.ycombinator.com/blog/how-a-became-engineer-at-b",
        "https://www.ycombinator.com/blog/seed-fundraising-guide",
        "https://www.ycombinator.com/blog/founder-hiring-playbook",
    ]


def test_extract_links_without_exclude_still_drops_images_and_duplicates() -> None:
    listing_html = (FIXTURES / "listing.html").read_text(encoding="utf-8")
    links = extract_links(listing_html, base_url="https://www.ycombinator.com/blog")
    assert "https://www.ycombinator.com/blog/content/images/x.jpg" not in links
    assert len(links) == len(set(link.rstrip("/") for link in links))
    assert "https://www.ycombinator.com/blog/author/alice" in links


def test_parse_article_extracts_clean_text_and_utc_date() -> None:
    article_html = (FIXTURES / "article.html").read_text(encoding="utf-8")
    fetched_at = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    item = parse_article(
        article_html,
        url="https://www.ycombinator.com/blog/scale-ai-infra",
        source_name="YC Blog",
        fetched_at=fetched_at,
    )
    assert item is not None
    assert "How Startups Scale AI Infrastructure" in item.title
    assert "Blog Navigation Menu" not in item.clean_text
    assert "Example Footer Legal Notice" not in item.clean_text
    assert "Sponsored Ad Banner" not in item.clean_text
    assert "analytics_script_noise" not in item.clean_text
    assert "managed inference endpoints" in item.clean_text
    assert item.published_at is not None
    assert item.published_at.tzinfo == timezone.utc


def test_parse_article_returns_none_for_empty_or_short_html() -> None:
    fetched_at = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    assert parse_article("", "https://example.com/a", "Test", fetched_at) is None
    short_html = "<html><body><article><p>Too short to keep.</p></article></body></html>"
    assert parse_article(short_html, "https://example.com/b", "Test", fetched_at) is None


def test_html_connector_fetch_handles_listing_and_article_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    connector = HTMLConnector(
        source_name="YC Blog",
        listing_url="https://www.ycombinator.com/blog",
        link_filter="/blog/",
        exclude=YC_EXCLUDE,
    )

    monkeypatch.setattr(html_mod, "fetch_bytes", lambda url: None)
    assert connector.fetch() == []

    listing_bytes = (FIXTURES / "listing.html").read_bytes()
    article_bytes = (FIXTURES / "article.html").read_bytes()

    def fake_fetch(url: str) -> bytes | None:
        if url == "https://www.ycombinator.com/blog":
            return listing_bytes
        if "seed-fundraising-guide" in url:
            return None
        return article_bytes

    monkeypatch.setattr(html_mod, "fetch_bytes", fake_fetch)
    items = connector.fetch()
    assert len(items) == 2
    assert [it.url for it in items] == [
        "https://www.ycombinator.com/blog/how-a-became-engineer-at-b",
        "https://www.ycombinator.com/blog/founder-hiring-playbook",
    ]


def test_http_fetch_bytes_retry_and_no_retry_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_mod.time, "sleep", lambda _: None)
    request = httpx.Request("GET", "https://example.com/feed")

    calls = {"5xx": 0}

    def fake_5xx_then_ok(url: str, **kwargs: object) -> httpx.Response:
        calls["5xx"] += 1
        if calls["5xx"] < 3:
            return httpx.Response(503, request=request)
        return httpx.Response(200, content=b"ok", request=request)

    monkeypatch.setattr(http_mod.httpx, "get", fake_5xx_then_ok)
    assert http_mod.fetch_bytes("https://example.com/feed") == b"ok"
    assert calls["5xx"] == 3

    calls["timeout"] = 0

    def fake_timeout(url: str, **kwargs: object) -> httpx.Response:
        calls["timeout"] += 1
        raise httpx.ReadTimeout("timed out", request=request)

    monkeypatch.setattr(http_mod.httpx, "get", fake_timeout)
    assert http_mod.fetch_bytes("https://example.com/feed") is None
    assert calls["timeout"] == 3

    calls["404"] = 0

    def fake_404(url: str, **kwargs: object) -> httpx.Response:
        calls["404"] += 1
        return httpx.Response(404, request=request)

    monkeypatch.setattr(http_mod.httpx, "get", fake_404)
    assert http_mod.fetch_bytes("https://example.com/feed") is None
    assert calls["404"] == 1

    calls["connect"] = 0

    def fake_connect_error(url: str, **kwargs: object) -> httpx.Response:
        calls["connect"] += 1
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setattr(http_mod.httpx, "get", fake_connect_error)
    assert http_mod.fetch_bytes("https://example.com/feed") is None
    assert calls["connect"] == 1


def test_parse_article_collapses_title_whitespace() -> None:
    body = " ".join(["Startup engineering paragraph with detailed infrastructure notes."] * 6)
    html = f"<html><head><title>First   Line\n  Second   Line</title></head><body><article><p>{body}</p></article></body></html>"
    item = parse_article(html, "https://example.com/p", "Test", datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc))
    assert item is not None
    assert item.title == "First Line Second Line"
