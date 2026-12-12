from datetime import datetime, timedelta, timezone
import json

from fastapi.testclient import TestClient
import pytest

from app.api.main import create_app
from app.digest import render_json, render_markdown
from app.extraction_pipeline import extract_all
from app.llm.base import MockLLM
from app.llm.cost import estimate_cost
from app.models import RawItem, RunStats, StoryCluster
from app.storage.db import DigestStore

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def _cluster(cid: str, title: str, text: str, age_hours: int = 2, urls: list[str] | None = None) -> StoryCluster:
    source_urls = urls or [f"https://example.com/{cid}"]
    items = [
        RawItem(
            title=title, url=url, source_name=f"Source{i}", clean_text=text,
            fetched_at=NOW, published_at=NOW - timedelta(hours=age_hours),
        )
        for i, url in enumerate(source_urls)
    ]
    return StoryCluster(cluster_id=cid, primary_item=items[0], items=items, source_urls=source_urls, published_at=items[0].published_at)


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


def test_spotlight_requires_two_sources_and_surfaces_spotlight_dropped(tmp_path) -> None:
    pad = " Deep technical product infrastructure coverage for startup teams." * 4
    c_spot_one = _cluster("s1", "SoloSpot launch", f"SoloSpot built an inference engine for edge hardware.{pad}")
    c_spot_two = _cluster(
        "s2", "MultiSpot platform", f"MultiSpot expanded low-latency model routing worldwide.{pad}",
        urls=["https://a.example/multispot", "https://b.example/multispot"],
    )
    c_fund_one = _cluster("f1", "FundOne raises $8M", f"FundOne raised $8M seed led by Peak XV.{pad}")

    def _spot_json(company: str, urls: list[str], span: str) -> str:
        return json.dumps({
            "relevant": True, "reason": "Spotlight candidate.",
            "item": {
                "section": "spotlight", "company": company, "what_they_do": "Builds AI systems.",
                "why_it_matters": "Major ecosystem shift.", "source_urls": urls,
                "evidence_span": span, "confidence": 0.9,
            },
        })

    fund_json = json.dumps({
        "relevant": True, "reason": "Funding news.",
        "item": {
            "section": "fundraising", "company": "FundOne", "round": "Seed", "amount": "$8M",
            "investors": ["Peak XV"], "summary": "FundOne raised $8M.",
            "source_urls": ["https://example.com/f1"],
            "evidence_span": "FundOne raised $8M seed led by Peak XV.", "confidence": 0.9,
        },
    })

    client = MockLLM([
        _spot_json("SoloSpot", ["https://example.com/s1"], "SoloSpot built an inference engine for edge hardware."),
        _spot_json("MultiSpot", ["https://a.example/multispot", "https://b.example/multispot"], "MultiSpot expanded low-latency model routing worldwide."),
        fund_json,
    ])
    stories, stats = extract_all([c_spot_one, c_spot_two, c_fund_one], client, now=NOW)

    assert [s.cluster_id for s in stories] == ["s2", "f1"]
    assert stats.spotlight_dropped == 1
    assert stats.items_irrelevant == 1

    store = DigestStore(tmp_path / "spot.db")
    store.save_run("r1", RunStats(items_published=2, spotlight_dropped=1, items_irrelevant=1), stories, created_at=NOW)
    saved = store.get_latest_run()
    assert saved is not None
    assert "spotlight_dropped=1" in render_markdown(saved)
    assert render_json(saved)["stats"]["spotlight_dropped"] == 1
    assert "Spotlight dropped: 1" in TestClient(create_app(store=store)).get("/").text
