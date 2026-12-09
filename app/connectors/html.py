from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup
import trafilatura

from app.connectors.base import Connector
from app.connectors.http import fetch_bytes
from app.models import RawItem

logger = logging.getLogger(__name__)

_MIN_ARTICLE_CHARS = 200
_IGNORED_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".pdf", ".ico")


def _parse_meta_date(raw_date: str | None) -> datetime | None:
    if not raw_date:
        return None
    for parser in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            dt = parser(raw_date.strip())
            # Date-only metadata (YYYY-MM-DD) parses as naive; assume UTC.
            if dt.tzinfo is None or dt.utcoffset() is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except (TypeError, ValueError):
            continue
    return None


def _extract_title_tag(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    return ""


def extract_links(
    listing_html: str,
    base_url: str,
    link_filter: str | None = None,
    exclude: tuple[str, ...] = (),
) -> list[str]:
    """Extract unique same-domain article URLs from listing HTML in page order."""
    base_host = urlparse(base_url).netloc.lower()
    base_key = urldefrag(base_url).url.rstrip("/")
    soup = BeautifulSoup(listing_html, "html.parser")

    links: list[str] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor["href"]).strip()
        if not raw_href or raw_href.startswith("#"):
            continue
        if raw_href.lower().startswith(("mailto:", "javascript:")):
            continue

        # urljoin resolves relative and protocol-relative ("//host/...") links cleanly.
        clean_url = urldefrag(urljoin(base_url, raw_href)).url
        parsed = urlparse(clean_url)
        if parsed.scheme.lower() not in {"http", "https"} or parsed.netloc.lower() != base_host:
            continue
        if parsed.path.lower().endswith(_IGNORED_EXTENSIONS):
            continue

        dedup_key = clean_url.rstrip("/")
        if dedup_key == base_key or dedup_key in seen:
            continue
        if link_filter and link_filter not in clean_url:
            continue
        if any(sub in clean_url for sub in exclude):
            continue

        seen.add(dedup_key)
        links.append(clean_url)

    return links


def parse_article(html: str, url: str, source_name: str, fetched_at: datetime) -> RawItem | None:
    """Extract main article text and metadata from HTML; return None if too short."""
    if not html or not html.strip():
        return None

    clean_text = (trafilatura.extract(html, include_comments=False, include_tables=False) or "").strip()
    if len(clean_text) < _MIN_ARTICLE_CHARS:
        return None

    meta = trafilatura.extract_metadata(html)
    title = meta.title.strip() if meta and meta.title else ""
    if not title:
        title = _extract_title_tag(html) or url
    published_at = _parse_meta_date(meta.date if meta else None)

    return RawItem(
        title=title, url=url, source_name=source_name,
        clean_text=clean_text, fetched_at=fetched_at, published_at=published_at,
    )


class HTMLConnector(Connector):
    def __init__(
        self,
        source_name: str,
        listing_url: str,
        max_articles: int = 10,
        link_filter: str | None = None,
        exclude: tuple[str, ...] = (),
    ) -> None:
        self.source_name = source_name
        self.listing_url = listing_url
        self.max_articles = max_articles
        self.link_filter = link_filter
        self.exclude = exclude

    def fetch(self) -> list[RawItem]:
        fetched_at = datetime.now(timezone.utc)
        listing_bytes = fetch_bytes(self.listing_url)
        if listing_bytes is None:
            return []

        listing_html = listing_bytes.decode("utf-8", errors="replace")
        urls = extract_links(
            listing_html,
            self.listing_url,
            link_filter=self.link_filter,
            exclude=self.exclude,
        )

        items: list[RawItem] = []
        for url in urls[: self.max_articles]:
            article_bytes = fetch_bytes(url)
            if article_bytes is None:
                logger.warning("Skipping unreachable article %s in %s", url, self.source_name)
                continue
            try:
                html = article_bytes.decode("utf-8", errors="replace")
                item = parse_article(html, url, self.source_name, fetched_at)
                if item is not None:
                    items.append(item)
            except Exception as exc:
                logger.warning("Failed parsing article %s in %s: %s", url, self.source_name, exc)

        return items
