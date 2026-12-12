import argparse
from collections.abc import Sequence
from datetime import datetime, timezone
import json
import logging
import re
from uuid import uuid4

from app.config import LLM_API_KEY, SOURCES
from app.connectors.base import Connector
from app.extraction_pipeline import extract_all
from app.llm.base import LLMClient, MockLLM
from app.llm.openai_compat import OpenAICompatClient
from app.models import RunStats, StoryCluster
from app.pipeline.ingest import run_ingestion
from app.prefilter import prefilter
from app.processing.urls import normalize_url
from app.rank import rank_stories
from app.storage.db import DigestStore


def _canned_json_for_cluster(cluster: StoryCluster) -> str:
    # Build grounded mock JSON from the cluster itself so offline runs populate valid items.
    primary = cluster.primary_item
    body = " ".join(primary.clean_text.split())
    words = re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", primary.title)
    if not words or len(body) < 15:
        return json.dumps({"relevant": False, "reason": "Mock skipped insufficient text.", "item": None})
    url = normalize_url(primary.url)
    return json.dumps({
        "relevant": True,
        "reason": "Mock digest item.",
        "item": {
            "section": "spotlight",
            "company": words[0],
            "what_they_do": body[:160],
            "why_it_matters": primary.title,
            "source_urls": [url],
            "evidence_span": body[:100],
            "confidence": 0.75,
        },
    })


def _merge_stats(ingest: RunStats, extract: RunStats, items_published: int = 0) -> RunStats:
    return RunStats(
        items_fetched=ingest.items_fetched,
        clusters=ingest.clusters,
        duplicates_merged=ingest.duplicates_merged,
        clusters_prefiltered=extract.clusters_prefiltered,
        items_published=items_published,
        llm_calls=extract.llm_calls,
        llm_retries=extract.llm_retries,
        llm_input_tokens=extract.llm_input_tokens,
        llm_output_tokens=extract.llm_output_tokens,
        llm_latency_seconds=extract.llm_latency_seconds,
        estimated_cost_usd=extract.estimated_cost_usd,
        extraction_failures=extract.extraction_failures,
        clusters_skipped=extract.clusters_skipped,
        stop_reason=extract.stop_reason,
        items_irrelevant=extract.items_irrelevant,
        spotlight_dropped=extract.spotlight_dropped,
        items_flagged=extract.items_flagged,
        budget_exhausted=extract.budget_exhausted,
    )


def run_digest(
    store: DigestStore,
    connectors: Sequence[Connector] | None = None,
    llm_client: LLMClient | None = None,
    use_live_llm: bool = False,
    limit: int | None = None,
    now: datetime | None = None,
) -> dict:
    """Run ingestion -> prefilter -> extraction -> verify -> rank -> SQLite save."""
    run_ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    # Treat limit <= 0 (e.g. Swagger's default 0) or None as unlimited.
    effective_limit = limit if (limit is not None and limit > 0) else None
    clusters, ingest_stats, _ = run_ingestion(SOURCES if connectors is None else connectors)

    if llm_client is not None:
        client = llm_client
        mode = "live" if isinstance(client, OpenAICompatClient) else "mock"
        model = getattr(client, "model", "mock")
    elif use_live_llm and LLM_API_KEY:
        client = OpenAICompatClient()
        mode = "live"
        model = client.model
    else:
        kept, _ = prefilter(clusters, now=run_ts)
        batch = kept[:effective_limit] if effective_limit is not None else kept
        client = MockLLM([_canned_json_for_cluster(c) for c in batch])
        mode = "mock"
        model = "mock"

    stories, extract_stats = extract_all(clusters, client, now=run_ts, limit=effective_limit)
    ranked = rank_stories(stories, now=run_ts)
    ranked_items = [story for bucket in ranked.values() for story in bucket]
    combined_stats = _merge_stats(ingest_stats, extract_stats, items_published=len(ranked_items))

    run_id = f"{run_ts.strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:6]}"
    store.save_run(run_id, combined_stats, ranked_items, created_at=run_ts, mode=mode, model=model)
    saved = store.get_run(run_id)
    assert saved is not None
    return saved


def main() -> None:
    parser = argparse.ArgumentParser(description="Run end-to-end digest pipeline and save to SQLite.")
    parser.add_argument("--live", action="store_true", help="Use live OpenAI-compatible LLM (requires LLM_API_KEY).")
    parser.add_argument("--limit", type=int, default=None, help="Cap kept clusters sent to extraction.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    result = run_digest(DigestStore(), use_live_llm=args.live, limit=args.limit)
    stats = result["stats"]
    total_items = sum(len(v) for v in result["items"].values())
    print(f"Saved run_id={result['run_id']} status={result['status']} items={total_items}")
    print(
        f"Stats: fetched={stats.items_fetched} clusters={stats.clusters} "
        f"failures={stats.extraction_failures} skipped={stats.clusters_skipped} "
        f"cost=${stats.estimated_cost_usd:.6f}"
    )
    if result["stop_reason"]:
        print(f"Stop reason: {result['stop_reason']}")


if __name__ == "__main__":
    main()
