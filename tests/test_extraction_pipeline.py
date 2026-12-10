from datetime import datetime, timedelta, timezone
import json

import pytest

from app.extraction_pipeline import extract_all
from app.llm.base import MockLLM
from app.llm.cost import estimate_cost
from app.models import RawItem, StoryCluster

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def _cluster(cid: str, title: str, text: str, age_hours: int = 2) -> StoryCluster:
    url = f"https://example.com/{cid}"
    item = RawItem(
        title=title,
        url=url,
        source_name="Example",
        clean_text=text,
        fetched_at=NOW,
        published_at=NOW - timedelta(hours=age_hours),
    )
    return StoryCluster(cluster_id=cid, primary_item=item, items=[item], source_urls=[url], published_at=item.published_at)


def test_extract_all_handles_relevant_irrelevant_failures_flagged_and_stats() -> None:
    long_pad = " Additional startup context for extraction pipeline testing." * 5
    c_valid = _cluster("c1", "Oolka raises $45M", f"Oolka raised $45M in Series B led by Bessemer Venture Partners.{long_pad}")
    c_irrel = _cluster("c2", "Event dates", f"Applications open for the 2027 demo day conference schedule.{long_pad}")
    c_fail = _cluster("c3", "Broken story", f"Acme AI announced new enterprise developer tools for teams.{long_pad}")
    c_halluc = _cluster("c4", "Beta raises $10M", f"Beta Labs raised $10M in seed funding from Sequoia Capital.{long_pad}")
    c_short = _cluster("c5", "Too short", "Short snippet.")

    resp_valid = json.dumps({
        "relevant": True, "reason": "Funding news.",
        "item": {
            "section": "fundraising", "company": "Oolka", "round": "Series B", "amount": "$45M",
            "investors": ["Bessemer Venture Partners"], "summary": "Oolka raised $45M.",
            "source_urls": ["https://example.com/c1"],
            "evidence_span": "Oolka raised $45M in Series B led by Bessemer Venture Partners",
            "confidence": 0.95,
        },
    })
    resp_irrel = json.dumps({"relevant": False, "reason": "Event schedule announcement.", "item": None})
    resp_halluc = json.dumps({
        "relevant": True, "reason": "Funding news.",
        "item": {
            "section": "fundraising", "company": "Beta Labs", "round": "Seed", "amount": "$99M",
            "investors": ["Sequoia Capital"], "summary": "Beta Labs raised $99M.",
            "source_urls": ["https://example.com/c4"],
            "evidence_span": "Beta Labs raised $10M in seed funding from Sequoia Capital",
            "confidence": 0.9,
        },
    })

    # c1 -> 1 call, c2 -> 1 call, c3 -> 2 bad JSON calls (fails), c4 -> 1 call (flagged amount).
    client = MockLLM([resp_valid, resp_irrel, "bad json 1", "bad json 2", resp_halluc], latency_seconds=0.1)
    stories, stats = extract_all([c_valid, c_irrel, c_fail, c_halluc, c_short], client, now=NOW)

    assert len(stories) == 2
    assert stories[0].cluster_id == "c1" and stories[0].item.needs_review is False
    assert stories[1].cluster_id == "c4" and stories[1].item.needs_review is True
    assert "amount not found in source" in stories[1].item.review_reasons

    assert stats.clusters == 5
    assert stats.clusters_prefiltered == 1
    assert stats.llm_calls == 5
    assert stats.llm_retries == 1
    assert stats.extraction_failures == 1
    assert stats.items_irrelevant == 1
    assert stats.items_flagged == 1
    assert stats.llm_latency_seconds == pytest.approx(0.5)
    assert stats.estimated_cost_usd == pytest.approx(estimate_cost(stats.llm_input_tokens, stats.llm_output_tokens))
