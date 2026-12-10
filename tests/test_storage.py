import contextlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

from app.extraction_pipeline import ExtractedStory
from app.models import RunStats
from app.schemas import FundraisingItem, HiringItem, SpotlightItem, TalentMoveItem
from app.storage.db import DigestStore

BASE_TS = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
EVIDENCE = "Verbatim source quote supporting this extracted item"


def _sample_stories() -> list[ExtractedStory]:
    return [
        ExtractedStory(
            cluster_id="c_fund",
            score=5.2,
            source_count=2,
            item=FundraisingItem(
                section="fundraising", company="Oolka", round="Series B", amount="$45M",
                investors=["Bessemer"], summary="Oolka raised $45M.",
                source_urls=["https://example.com/oolka"], evidence_span=EVIDENCE, confidence=0.95,
            ),
        ),
        ExtractedStory(
            cluster_id="c_talent",
            score=4.1,
            source_count=1,
            item=TalentMoveItem(
                section="talent_move", person="Puneet Kala", previous_role=None,
                new_role="CTO at PhysicsWallah", summary="Appointed CTO.",
                source_urls=["https://example.com/pw"], evidence_span=EVIDENCE, confidence=0.9,
            ),
        ),
        ExtractedStory(
            cluster_id="c_hire",
            score=2.3,
            source_count=1,
            item=HiringItem(
                section="hiring", company="Gamma", stage="Seed", notable_roles=["Founding Engineer"],
                apply_or_source_url="https://example.com/gamma", source_urls=["https://example.com/gamma"],
                evidence_span=EVIDENCE, confidence=0.8, needs_review=True, review_reasons=["apply URL not in source"],
            ),
        ),
        ExtractedStory(
            cluster_id="c_spot",
            score=4.8,
            source_count=2,
            item=SpotlightItem(
                section="spotlight", company="Curium", what_they_do="AI visibility platform.",
                why_it_matters="Helps brands in LLM search.", source_urls=["https://example.com/curium"],
                evidence_span=EVIDENCE, confidence=0.88,
            ),
        ),
    ]


def test_empty_db_returns_none_and_empty_list(tmp_path: Path) -> None:
    store = DigestStore(tmp_path / "nested" / "digest.db")
    assert store.get_latest_run() is None
    assert store.get_run("missing") is None
    assert store.list_runs() == []


def test_save_and_roundtrip_all_four_item_types_and_stats(tmp_path: Path) -> None:
    store = DigestStore(tmp_path / "digest.db")
    stats = RunStats(items_fetched=20, clusters=15, duplicates_merged=5, llm_calls=10, items_flagged=1)
    stories = _sample_stories()

    store.save_run("run-1", stats, stories, created_at=BASE_TS)
    loaded = store.get_latest_run()

    assert loaded is not None
    assert loaded["run_id"] == "run-1"
    assert loaded["status"] == "completed"
    assert loaded["created_at"] == BASE_TS
    assert loaded["stats"] == stats
    assert isinstance(loaded["items"]["fundraising"][0], FundraisingItem)
    assert isinstance(loaded["items"]["talent_move"][0], TalentMoveItem)
    assert isinstance(loaded["items"]["hiring"][0], HiringItem)
    assert isinstance(loaded["items"]["spotlight"][0], SpotlightItem)
    hiring = loaded["items"]["hiring"][0]
    assert hiring.needs_review is True
    assert hiring.review_reasons == ["apply URL not in source"]


def test_resaving_same_run_and_cluster_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "digest.db"
    store = DigestStore(db_path)
    stories = _sample_stories()[:1]
    stats = RunStats(clusters=1)

    store.save_run("run-dup", stats, stories, created_at=BASE_TS)
    updated_story = stories[0].model_copy(update={
        "item": stories[0].item.model_copy(update={"needs_review": True, "review_reasons": ["rechecked"]}),
    })
    store.save_run("run-dup", stats, [updated_story], created_at=BASE_TS)

    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        count = conn.execute("SELECT COUNT(*) FROM digest_items WHERE run_id = 'run-dup'").fetchone()[0]
    assert count == 1
    loaded = store.get_run("run-dup")
    assert loaded is not None
    assert loaded["items"]["fundraising"][0].review_reasons == ["rechecked"]


def test_multiple_runs_ordering_and_partial_budget_status(tmp_path: Path) -> None:
    store = DigestStore(tmp_path / "digest.db")
    older_ts = BASE_TS - timedelta(hours=2)
    newer_ts = BASE_TS

    store.save_run("run-old", RunStats(clusters=4), _sample_stories()[:1], created_at=older_ts)
    store.save_run("run-new", RunStats(clusters=5, budget_exhausted=True), _sample_stories()[1:2], created_at=newer_ts)

    latest = store.get_latest_run()
    assert latest is not None
    assert latest["run_id"] == "run-new"
    assert latest["status"] == "partial"

    runs = store.list_runs()
    assert [r["run_id"] for r in runs] == ["run-new", "run-old"]
    assert runs[0]["status"] == "partial"
    assert runs[1]["status"] == "completed"

    older = store.get_run("run-old")
    assert older is not None and older["run_id"] == "run-old"
