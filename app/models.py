from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator, BaseModel


def _ensure_utc(dt: datetime) -> datetime:
    # Reject naive datetimes so all timestamps stay unambiguously in UTC.
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware")
    return dt.astimezone(timezone.utc)


UTCDatetime = Annotated[datetime, AfterValidator(_ensure_utc)]


class RawItem(BaseModel):
    title: str
    url: str
    source_name: str
    clean_text: str
    fetched_at: UTCDatetime
    published_at: UTCDatetime | None = None


class StoryCluster(BaseModel):
    cluster_id: str
    primary_item: RawItem
    items: list[RawItem]
    source_urls: list[str]
    published_at: UTCDatetime | None = None


class RunStats(BaseModel):
    items_fetched: int = 0
    clusters: int = 0
    duplicates_merged: int = 0
    clusters_prefiltered: int = 0
    items_published: int = 0
    llm_calls: int = 0
    llm_retries: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    llm_latency_seconds: float = 0.0
    estimated_cost_usd: float = 0.0
    extraction_failures: int = 0
    clusters_skipped: int = 0
    stop_reason: str = ""
    items_irrelevant: int = 0
    spotlight_dropped: int = 0
    items_flagged: int = 0
    budget_exhausted: bool = False
