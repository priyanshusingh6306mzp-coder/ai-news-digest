from app.processing.urls import normalize_url


def test_url_variants_normalize_equally() -> None:
    expected = "https://example.com/news/acme-series-a?id=42&page=2"
    variants = [
        "HTTPS://WWW.Example.COM/news/acme-series-a/?page=2&utm_source=x&id=42#top",
        "https://example.com/news/acme-series-a?utm_medium=email&fbclid=abc&id=42&page=2",
        "https://www.example.com/news/acme-series-a/?gclid=1&ref=hn&source=rss&mc_cid=9&mc_eid=8&id=42&page=2",
    ]
    for url in variants:
        assert normalize_url(url) == expected


def test_root_trailing_slash_normalized() -> None:
    assert normalize_url("https://www.example.com/") == "https://example.com"
    assert normalize_url("https://example.com") == "https://example.com"


def test_malformed_url_returned_unchanged() -> None:
    for bad in ["not a valid url", "", "http://[invalid-ipv6", "/relative/path"]:
        assert normalize_url(bad) == bad
