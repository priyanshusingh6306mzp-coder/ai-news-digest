from datetime import datetime, timezone
import random

import pytest

from app.models import RawItem
from app.processing import dedup
from app.processing.dedup import SIMILARITY_THRESHOLD, cluster_items, is_roundup, pair_score, pairwise_scores

FETCHED = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def _make_item(
    title: str,
    url: str,
    clean_text: str = "",
    published_at: datetime | None = None,
    source_name: str = "Test Source",
) -> RawItem:
    return RawItem(
        title=title,
        url=url,
        source_name=source_name,
        clean_text=clean_text,
        fetched_at=FETCHED,
        published_at=published_at,
    )


def test_same_funding_round_different_wording_clusters_together() -> None:
    a = _make_item(
        title="Acme Robotics raises $10M Series A",
        url="https://technews.example/acme-series-a",
        clean_text="Acme Robotics closed a $10M Series A funding round led by Sequoia Capital for warehouse bots.",
        published_at=datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc),
        source_name="TechNews",
    )
    b = _make_item(
        title="Sequoia backs Acme Robotics with 10 million investment",
        url="https://venture.example/acme-deal",
        clean_text="Warehouse bots maker Acme Robotics secured 10 million in new Series A capital from Sequoia Capital.",
        published_at=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc),
        source_name="VentureBeat",
    )

    clusters, stats = cluster_items([a, b])
    assert len(clusters) == 1
    assert len(clusters[0].source_urls) == 2
    assert stats.items_fetched == 2
    assert stats.clusters == 1
    assert stats.duplicates_merged == 1


def test_distinct_stories_form_separate_clusters() -> None:
    a = _make_item(
        title="Acme AI Launches Developer SDK",
        url="https://news.example/acme-sdk",
        clean_text="Acme AI released an open source Python SDK for local inference.",
        published_at=datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc),
    )
    b = _make_item(
        title="Beta Energy Opens Battery Factory",
        url="https://news.example/beta-factory",
        clean_text="Beta Energy broke ground on a lithium manufacturing plant in Nevada.",
        published_at=datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc),
    )

    clusters, stats = cluster_items([a, b])
    assert len(clusters) == 2
    assert stats.duplicates_merged == 0
    # Newest cluster should be first.
    assert clusters[0].primary_item.title == "Beta Energy Opens Battery Factory"


def test_same_url_with_different_utm_merges_into_one_cluster() -> None:
    a = _make_item(
        title="Gamma Hiring Engineers",
        url="https://example.com/gamma?utm_source=rss",
        clean_text="Short snippet.",
        source_name="Inc42",
    )
    b = _make_item(
        title="Gamma Hiring Engineers",
        url="https://www.example.com/gamma/?utm_source=newsletter&fbclid=123",
        clean_text="Much longer detailed article about Gamma hiring founding engineers.",
        source_name="Inc42",
    )

    clusters, stats = cluster_items([a, b])
    assert len(clusters) == 1
    assert clusters[0].source_urls == ["https://example.com/gamma"]
    assert clusters[0].primary_item.clean_text == b.clean_text
    assert stats.duplicates_merged == 1


def test_empty_and_single_item() -> None:
    empty_clusters, empty_stats = cluster_items([])
    assert empty_clusters == []
    assert empty_stats.items_fetched == 0
    assert empty_stats.clusters == 0
    assert empty_stats.duplicates_merged == 0

    single = _make_item("Solo Story", "https://example.com/solo", "Solo content.")
    clusters, stats = cluster_items([single])
    assert len(clusters) == 1
    assert clusters[0].source_urls == ["https://example.com/solo"]
    assert stats.items_fetched == 1
    assert stats.clusters == 1
    assert stats.duplicates_merged == 0


def test_shuffled_input_order_produces_same_clusters() -> None:
    items = [
        _make_item("Acme raises ₹40 crore", "https://a.example/1", "Acme raised ₹40 crore led by Peak XV.", source_name="Source A"),
        _make_item("Peak XV backs Acme with 40 crore round", "https://b.example/2", "Acme closed a 40 crore round with Peak XV.", source_name="Source B"),
        _make_item("Delta Cloud hires CTO", "https://c.example/3", "Delta Cloud appointed a new CTO from Stripe.", source_name="Source C"),
        _make_item("Epsilon Bio opens lab", "https://d.example/4", "Epsilon Bio opened a biotech lab in Boston.", source_name="Source D"),
    ]
    baseline_clusters, _ = cluster_items(items)
    baseline_sets = {frozenset(c.source_urls) for c in baseline_clusters}

    shuffled = list(items)
    random.Random(42).shuffle(shuffled)
    shuffled_clusters, _ = cluster_items(shuffled)
    shuffled_sets = {frozenset(c.source_urls) for c in shuffled_clusters}

    assert baseline_sets == shuffled_sets


def test_empty_clean_text_does_not_crash() -> None:
    items = [
        _make_item("", "https://a.example/1", ""),
        _make_item("The and of", "https://b.example/2", ""),
    ]
    clusters, stats = cluster_items(items)
    assert len(clusters) == 2
    assert stats.clusters == 2


def test_bonus_required_for_paraphrased_funding_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    a = _make_item(
        title="Acme Robotics raises $10M Series A",
        url="https://technews.example/acme-series-a",
        clean_text="Acme Robotics closed a $10M Series A funding round led by Sequoia Capital for warehouse bots.",
        source_name="TechNews",
    )
    b = _make_item(
        title="Sequoia backs Acme Robotics with 10 million investment",
        url="https://venture.example/acme-deal",
        clean_text="Warehouse bots maker Acme Robotics secured 10 million in new Series A capital from Sequoia Capital.",
        source_name="VentureBeat",
    )

    score_with_bonus = pair_score(a, b)
    print(f"\nparaphrase_pair score (with bonus): {score_with_bonus:.4f}")
    clusters_default, _ = cluster_items([a, b])
    assert len(clusters_default) == 1

    monkeypatch.setattr(dedup, "SIGNAL_BONUS", 0.0)
    score_without_bonus = pair_score(a, b)
    print(f"paraphrase_pair score (bonus=0): {score_without_bonus:.4f}")
    clusters_no_bonus, _ = cluster_items([a, b])
    assert len(clusters_no_bonus) == 2


def test_false_merge_guard_different_companies_same_amount() -> None:
    a = _make_item(
        title="Acme Robotics raises $10M Series A",
        url="https://technews.example/acme-10m",
        clean_text=(
            "Acme Robotics closed a $10M Series A round led by Sequoia Capital to build "
            "autonomous warehouse picking robots across North American fulfillment centers."
        ),
    )
    b = _make_item(
        title="Globex Foods raises $10M Series A",
        url="https://foodnews.example/globex-10m",
        clean_text=(
            "Globex Foods secured a $10M Series A led by Andreessen Horowitz to expand "
            "plant-based dairy manufacturing and grocery distribution across Europe."
        ),
    )

    score = pair_score(a, b)
    print(f"\nfalse_merge_pair score: {score:.4f}")
    clusters, _ = cluster_items([a, b])
    assert len(clusters) == 2


def test_transitive_chaining_in_union_find() -> None:
    # Single-linkage union-find merges A, B, and C whenever A~B and B~C, even if A and C
    # are dissimilar. In real feeds a broad roundup article (B) can bridge unrelated stories.
    a = _make_item(
        title="Acme Robotics launches autonomous warehouse forklift",
        url="https://a.example/acme-forklift",
        clean_text="Acme Robotics unveiled an autonomous warehouse forklift with LiDAR navigation.",
        source_name="Source A",
    )
    b = _make_item(
        title="Acme Robotics launches warehouse forklift while Zeta Cloud acquires OpsDB",
        url="https://b.example/daily-roundup",
        clean_text=(
            "Acme Robotics unveiled an autonomous warehouse forklift with LiDAR navigation. "
            "Separately, Zeta Cloud acquired OpsDB to boost enterprise database observability."
        ),
        source_name="Source B",
    )
    c = _make_item(
        title="Zeta Cloud acquires OpsDB for observability",
        url="https://c.example/zeta-opsdb",
        clean_text="Zeta Cloud acquired OpsDB to boost enterprise database observability.",
        source_name="Source C",
    )

    ab, bc, ac = pair_score(a, b), pair_score(b, c), pair_score(a, c)
    print(f"\nchain scores: A-B={ab:.4f}, B-C={bc:.4f}, A-C={ac:.4f}")
    clusters, _ = cluster_items([a, b, c])
    assert ac < SIMILARITY_THRESHOLD
    # Today union-find transitively merges all three into 1 cluster.
    assert len(clusters) == 1
    assert len(clusters[0].source_urls) == 3


def test_same_normalized_url_keeps_earliest_published_at() -> None:
    earlier = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
    later = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
    a = _make_item(
        title="Delta AI Update",
        url="https://example.com/delta?utm_source=rss",
        clean_text="Delta AI released v2.",
        published_at=later,
    )
    b = _make_item(
        title="Delta AI Update",
        url="https://www.example.com/delta/?utm_source=newsletter",
        clean_text="Delta AI released v2 with longer summary.",
        published_at=earlier,
    )

    clusters, _ = cluster_items([a, b])
    assert len(clusters) == 1
    assert clusters[0].published_at == earlier


def test_batch_pairwise_scores_matches_clustering_and_corpus_pair_score() -> None:
    items = [
        _make_item(
            "Acme Robotics raises $10M Series A",
            "https://a.example/acme",
            "Acme Robotics closed a $10M Series A funding round led by Sequoia Capital.",
            source_name="Source A",
        ),
        _make_item(
            "Sequoia backs Acme Robotics with 10 million investment",
            "https://b.example/acme-2",
            "Warehouse robotics startup Acme Robotics secured 10 million in Series A capital from Sequoia Capital.",
            source_name="Source B",
        ),
        _make_item(
            "Zeta Cloud acquires OpsDB for $45M",
            "https://c.example/zeta",
            "Zeta Cloud acquired OpsDB for $45M to expand database observability tooling.",
            source_name="Source A",
        ),
        _make_item(
            "OpsDB bought by Zeta Cloud in 45 million deal",
            "https://d.example/zeta-2",
            "Database observability vendor OpsDB was acquired by Zeta Cloud for 45 million.",
            source_name="Source B",
        ),
        _make_item(
            "SolarGrid expands battery plants in Texas",
            "https://e.example/solar",
            "SolarGrid announced two utility-scale lithium battery plants in west Texas.",
            source_name="Source C",
        ),
        _make_item(
            "MedBio starts Phase 2 clinical trials",
            "https://f.example/medbio",
            "MedBio enrolled patients for a Phase 2 oncology drug study in Boston.",
            source_name="Source D",
        ),
    ]

    scores = pairwise_scores(items)
    clusters, _ = cluster_items(items)
    assert len(clusters) == 4

    index_by_url = {it.url: idx for idx, it in enumerate(items)}
    for cluster in clusters:
        if len(cluster.items) >= 2:
            for a_idx in range(len(cluster.items)):
                for b_idx in range(a_idx + 1, len(cluster.items)):
                    i = index_by_url[cluster.items[a_idx].url]
                    j = index_by_url[cluster.items[b_idx].url]
                    pair = (min(i, j), max(i, j))
                    assert scores[pair] >= SIMILARITY_THRESHOLD

    for (i, j), batch_score in scores.items():
        assert pair_score(items[i], items[j], corpus=items) == pytest.approx(batch_score)


def test_roundup_guard_prevents_merging_real_roundup_titles() -> None:
    roundup_1 = _make_item(
        "Startup news and updates: Daily roundup (December 9, 2026)",
        "https://ys.example/roundup-1",
        "Pratilipi built for India's evolving storytelling landscape and raised capital.",
    )
    pratilipi = _make_item(
        "How Pratilipi built for India's evolving storytelling landscape",
        "https://ys.example/pratilipi",
        "Pratilipi built for India's evolving storytelling landscape and raised capital.",
    )
    roundup_2 = _make_item(
        "Razorpay gets leaner ahead of IPO; AI a key differentiator for SMB hiring: LinkedIn",
        "https://ys.example/roundup-2",
        "Ahead of IPO, PhonePe posts maiden profit of Rs 201 Cr in H1 FY27.",
    )
    phonepe = _make_item(
        "Ahead of IPO, PhonePe posts maiden profit of Rs 201 Cr",
        "https://ys.example/phonepe",
        "Ahead of IPO, PhonePe posts maiden profit of Rs 201 Cr in H1 FY27.",
    )

    assert pairwise_scores([roundup_1, pratilipi])[(0, 1)] == 0.0
    assert pairwise_scores([roundup_2, phonepe])[(0, 1)] == 0.0
    clusters_a, _ = cluster_items([roundup_1, pratilipi])
    clusters_b, _ = cluster_items([roundup_2, phonepe])
    assert len(clusters_a) == 2
    assert len(clusters_b) == 2


def test_roundup_substring_limitation_flags_daily_active_users() -> None:
    # Substring matching on "daily" or ";" intentionally flags even non-roundup headlines;
    # acceptable trade-off for now, noted here as a known limitation.
    normal_daily = _make_item("Daily active users double at Acme", "https://example.com/acme-dau", "Growth update.")
    normal_semicolon = _make_item("Acme launches SDK; enterprise tier follows", "https://example.com/acme-sdk", "Release.")
    assert is_roundup(normal_daily) is True
    assert is_roundup(normal_semicolon) is True
