from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.connectors.base import Connector
from app.digest import render_json, render_markdown, write_edition_files
from app.llm.base import MockLLM
from app.models import RawItem, RunStats
from app.rank import ExtractedStory
from app.schemas import FundraisingItem, HiringItem, SpotlightItem, TalentMoveItem
from app.storage.db import DigestStore

_NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


class _StubConnector(Connector):
    def __init__(self, items: list[RawItem]) -> None:
        self._items = items

    def fetch(self) -> list[RawItem]:
        return list(self._items)


def _sample_run() -> dict:
    fund = FundraisingItem(
        section="fundraising", company="Acme AI", round="Series A", amount="$12M",
        investors=["Peak XV"], summary="Acme AI raised $12M.",
        source_urls=["https://example.com/acme"],
        evidence_span="Acme AI raised $12M in Series A funding.",
        confidence=0.9, needs_review=True, review_reasons=["amount not found in source"],
    )
    move = TalentMoveItem(
        section="talent_move", person="Jane Doe", previous_role="VP at Foo",
        new_role="CTO at Bar", summary="Jane Doe joined Bar as CTO.",
        source_urls=["https://example.com/jane"],
        evidence_span="Jane Doe joins Bar as chief technology officer.", confidence=0.85,
    )
    spot = SpotlightItem(
        section="spotlight", company="Nova Labs", what_they_do="Builds edge chips.",
        why_it_matters="Cuts inference power in half.", source_urls=["https://example.com/nova"],
        evidence_span="Nova Labs builds low-power edge inference chips.", confidence=0.8,
    )
    return {
        "run_id": "20261210T120000Z-abc123", "created_at": _NOW, "status": "completed",
        "mode": "mock", "model": "mock",
        "stats": RunStats(
            items_fetched=10, clusters=8, duplicates_merged=2, clusters_prefiltered=3,
            items_published=3, items_flagged=1, llm_input_tokens=1200,
            llm_output_tokens=300, estimated_cost_usd=0.0003,
        ),
        "items": {"fundraising": [fund], "talent_move": [move], "hiring": [], "spotlight": [spot]},
        "scores": {"fundraising": [4.5], "talent_move": [3.2], "hiring": [], "spotlight": [2.8]},
    }


def test_render_markdown_and_json_roundtrip(tmp_path) -> None:
    run = _sample_run()
    md = render_markdown(run)
    assert "Mock data, not real extraction" in md
    assert "published=3" in md
    assert "Needs review: amount not found in source" in md
    assert "No qualifying items this edition." in md
    positions = [md.index(h) for h in (
        "## Fundraising", "## Talent and Leadership Moves", "## Startups Hiring", "## Company Spotlight"
    )]
    assert positions == sorted(positions)

    payload = json.loads(json.dumps(render_json(run)))
    assert payload["edition_id"] == run["run_id"]
    assert payload["mode"] == "mock"
    assert [s["title"] for s in payload["sections"]] == [
        "Fundraising", "Talent and Leadership Moves", "Startups Hiring", "Company Spotlight"
    ]
    assert payload["sections"][0]["items"][0]["source_urls"] == ["https://example.com/acme"]

    md_path, json_path = write_edition_files(run, tmp_path)
    assert md_path.read_text(encoding="utf-8") == md
    assert json.loads(json_path.read_text(encoding="utf-8")) == payload


def test_editions_endpoints_and_live_guard(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("app.api.main.config.LLM_API_KEY", "")
    store = DigestStore(tmp_path / "digest.db")
    edition_dir = tmp_path / "editions"
    raw = RawItem(
        title="Beta raises $5M Seed", url="https://example.com/beta", source_name="TC",
        clean_text="Beta AI announced a $5M seed round led by SeedCo to expand its developer workflow automation suite.",
        fetched_at=_NOW, published_at=_NOW,
    )
    canned = json.dumps({
        "relevant": True, "reason": "Funding round.",
        "item": {
            "section": "fundraising", "company": "Beta", "round": "Seed", "amount": "$5M",
            "investors": ["SeedCo"], "summary": "Beta raised $5M seed.",
            "source_urls": ["https://example.com/beta"],
            "evidence_span": "Beta AI announced a $5M seed round led by SeedCo", "confidence": 0.9,
        },
    })
    app = create_app(
        store=store, connectors=[_StubConnector([raw])], llm_client=MockLLM([canned]), edition_dir=edition_dir,
    )
    client = TestClient(app)

    assert client.get("/editions/latest").status_code == 404
    assert client.post("/editions/generate", json={"live": True}).status_code == 400

    gen = client.post("/editions/generate", json={"live": False})
    assert gen.status_code == 200
    assert gen.json()["mode"] == "mock"
    assert (edition_dir / "edition.md").exists() and (edition_dir / "edition.json").exists()

    latest = client.get("/editions/latest")
    assert latest.status_code == 200 and latest.json()["mode"] == "mock"
    assert latest.json()["stats"]["items_published"] == 1

    md_resp = client.get("/editions/latest.md")
    assert md_resp.status_code == 200
    assert md_resp.headers["content-type"].startswith("text/markdown")
    assert "Mock data, not real extraction" in md_resp.text


def test_html_and_markdown_safety(tmp_path) -> None:
    store = DigestStore(tmp_path / "safety.db")
    item = HiringItem(
        section="hiring", company="<script>alert(1)</script> Corp", stage="Series A",
        notable_roles=["ML Engineer"], apply_or_source_url="javascript:alert(1)",
        source_urls=["javascript:alert(1)", "https://example.com/jobs"],
        evidence_span="Hiring ML engineers for core platform team.", confidence=0.8,
    )
    store.save_run(
        "run-safe", RunStats(items_published=1),
        [ExtractedStory(cluster_id="c1", item=item, published_at=_NOW, source_count=1, score=2.0)],
        created_at=_NOW, mode="mock", model="mock",
    )
    saved = store.get_latest_run()
    assert saved is not None and "javascript:" not in render_markdown(saved)

    html = TestClient(create_app(store=store)).get("/").text
    assert "Mock data, not real extraction" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert 'href="javascript:' not in html
    assert 'href="https://example.com/jobs"' in html
