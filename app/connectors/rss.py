import calendar
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
from typing import Any

from bs4 import BeautifulSoup
import feedparser

from app.connectors.base import Connector
from app.connectors.http import fetch_bytes
from app.models import RawItem

logger = logging.getLogger(__name__)


def _clean_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    # Strip executable/styling blocks before extracting visible text.
    for tag in soup(["script", "style"]):
        tag.decompose()
    return " ".join(soup.get_text(separator=" ").split())


def _extract_raw_body(entry: Any) -> str:
    content_blocks = entry.get("content") or []
    for block in content_blocks:
        if isinstance(block, dict) and block.get("value"):
            return str(block["value"])
    return str(entry.get("summary") or "")


def _parse_published_at(entry: Any) -> datetime | None:
    parsed_struct = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed_struct is not None:
        try:
            # feedparser normalizes *_parsed tuples to UTC struct_time.
            return datetime.fromtimestamp(calendar.timegm(parsed_struct), tz=timezone.utc)
        except (TypeError, ValueError, OverflowError):
            pass

    raw_date = entry.get("published") or entry.get("updated")
    if not raw_date:
        return None
    for parser in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            dt = parser(str(raw_date).strip())
            if dt.tzinfo is None or dt.utcoffset() is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except (TypeError, ValueError):
            continue
    return None


class RSSConnector(Connector):
    def __init__(self, source_name: str, feed_url: str) -> None:
        self.source_name = source_name
        self.feed_url = feed_url

    def fetch(self) -> list[RawItem]:
        fetched_at = datetime.now(timezone.utc)
        content = fetch_bytes(self.feed_url)
        if content is None:
            return []
        return self.parse(content, fetched_at=fetched_at)

    def parse(self, content: bytes, fetched_at: datetime | None = None) -> list[RawItem]:
        # Capture fetch time once when invoked directly without fetch().
        batch_fetched_at = fetched_at or datetime.now(timezone.utc)
        feed = feedparser.parse(content)
        items: list[RawItem] = []

        for idx, entry in enumerate(feed.entries):
            try:
                title = " ".join(str(entry.get("title") or "").split())
                url = str(entry.get("link") or "").strip()
                if not title or not url:
                    raise ValueError("missing required title or link")

                clean_text = _clean_html(_extract_raw_body(entry))
                published_at = _parse_published_at(entry)
                items.append(
                    RawItem(
                        title=title,
                        url=url,
                        source_name=self.source_name,
                        clean_text=clean_text,
                        fetched_at=batch_fetched_at,
                        published_at=published_at,
                    )
                )
            except Exception as exc:
                logger.warning("Skipping malformed entry %d in %s: %s", idx, self.source_name, exc)

        return items
