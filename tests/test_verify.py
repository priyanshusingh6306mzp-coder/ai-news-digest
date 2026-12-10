from datetime import datetime, timezone
import json
from pathlib import Path

from app.models import RawItem, StoryCluster
from app.processing.urls import normalize_url
from app.schemas import FundraisingItem, HiringItem, SpotlightItem, TalentMoveItem
from app.verify import verify_item, verify_items

FIXTURE = Path(__file__).parent / "fixtures" / "real_pairs.json"
FETCHED = datetime(2026, 12, 10, 5, 30, tzinfo=timezone.utc)


def _cluster_from_keys(*keys: str, cluster_id: str = "c1") -> StoryCluster:
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    items = [
        RawItem(title=raw[k]["title"], url=raw[k]["url"], source_name=raw[k]["source"],
                clean_text=raw[k]["clean_text"], fetched_at=FETCHED)
        for k in keys
    ]
    return StoryCluster(cluster_id=cluster_id, primary_item=items[0], items=items,
                        source_urls=[normalize_url(it.url) for it in items])


def _oolka_item(cluster: StoryCluster, **overrides: object) -> FundraisingItem:
    data = {
        "section": "fundraising", "company": "Oolka", "round": "Series B", "amount": "$45M",
        "investors": ["Bessemer Venture Partners"], "summary": "Oolka raised $45M in Series B led by Bessemer.",
        "source_urls": [cluster.source_urls[0]],
        "evidence_span": "Oolka has raised $45 Mn (about ₹415 Cr) in a Series B funding round", "confidence": 0.95,
    }
    data.update(overrides)
    return FundraisingItem(**data)


def test_correct_oolka_item_gets_no_flags() -> None:
    cluster = _cluster_from_keys("oolka_inc42", "oolka_ys")
    verified = verify_item(_oolka_item(cluster), cluster)
    assert verified.needs_review is False
    assert verified.review_reasons == []


def test_hallucinated_and_unparseable_amounts_flagged() -> None:
    cluster = _cluster_from_keys("oolka_inc42", "oolka_ys")
    bad_amt = verify_item(_oolka_item(cluster, amount="$450M"), cluster)
    assert bad_amt.needs_review is True
    assert "amount not found in source" in bad_amt.review_reasons

    unparseable = verify_item(_oolka_item(cluster, amount="several million"), cluster)
    assert unparseable.needs_review is True
    assert "amount unparseable" in unparseable.review_reasons


def test_hallucinated_company_and_person_flagged() -> None:
    cluster = _cluster_from_keys("curium_inc42", "curium_ys")
    bad_company = verify_item(
        SpotlightItem(
            section="spotlight", company="FakeCorp", what_they_do="AI visibility platform.",
            why_it_matters="Helps brands appear in LLM answers.", source_urls=[cluster.source_urls[0]],
            evidence_span="helps brands create and optimise content to influence buying decisions", confidence=0.85,
        ),
        cluster,
    )
    assert bad_company.needs_review is True and "company not found" in bad_company.review_reasons

    bad_person = verify_item(
        TalentMoveItem(
            section="talent_move", person="John Doe", previous_role=None, new_role="CEO at Curium",
            summary="John Doe joined Curium.", source_urls=[cluster.source_urls[0]],
            evidence_span="announced a fund raise of $9 Mn (₹83.3 Cr) in a seed funding round", confidence=0.8,
        ),
        cluster,
    )
    assert bad_person.needs_review is True and "person not found" in bad_person.review_reasons


def test_missing_evidence_and_curly_apostrophe_or_spacing_normalization() -> None:
    phonepe = _cluster_from_keys("phonepe_inc42", "phonepe_ys")
    missing_ev = verify_item(_oolka_item(
        phonepe, company="PhonePe", amount="₹201 Cr", investors=[],
        evidence_span="Completely fabricated quote not appearing in any source text",
    ), phonepe)
    assert missing_ev.needs_review is True and "evidence not found in source" in missing_ev.review_reasons

    # Source contains curly apostrophe "fintech’s"; straight apostrophe + extra whitespace must still match.
    curly_ok = verify_item(_oolka_item(
        phonepe, company="PhonePe", amount="₹201 Cr", investors=[],
        evidence_span="The Walmart-backed   fintech's revenue from   operations grew 24.89% YoY",
    ), phonepe)
    assert curly_ok.needs_review is False


def test_source_url_not_in_cluster_flagged() -> None:
    cluster = _cluster_from_keys("oolka_inc42")
    flagged = verify_item(_oolka_item(cluster, source_urls=["https://other.example/unrelated"]), cluster)
    assert flagged.needs_review is True and "source URL not in cluster" in flagged.review_reasons


def test_amount_written_differently_matches_existing_normalizer() -> None:
    oolka = _cluster_from_keys("oolka_inc42")
    assert verify_item(_oolka_item(oolka, amount="45 million dollars"), oolka).needs_review is False
    assert verify_item(_oolka_item(oolka, amount=None), oolka).needs_review is False

    phonepe = _cluster_from_keys("phonepe_inc42")
    phonepe_rs = verify_item(_oolka_item(
        phonepe, company="PhonePe", amount="Rs 201 Cr", investors=[],
        evidence_span="PhonePe reported its first consolidated net profit of ₹201.2 Cr",
    ), phonepe)
    assert phonepe_rs.needs_review is False


def test_word_boundary_and_hallucinated_investor_checks() -> None:
    cluster = _cluster_from_keys("oolka_inc42")
    # "Ola" must not match as a substring inside "Motorola" or any other word.
    moto = cluster.model_copy(update={
        "items": [cluster.items[0].model_copy(update={"clean_text": "Motorola launched a new phone in India today."})]
    })
    ola_item = _oolka_item(
        moto, company="Ola", amount=None, investors=[],
        evidence_span="Motorola launched a new phone in India today.",
    )
    ola_verified = verify_item(ola_item, moto)
    assert ola_verified.needs_review is True and "company not found" in ola_verified.review_reasons

    bad_inv = verify_item(_oolka_item(cluster, investors=["Bessemer Venture Partners", "Fake Ventures"]), cluster)
    assert bad_inv.needs_review is True and "investor not found: Fake Ventures" in bad_inv.review_reasons


def test_verify_item_only_mutates_review_fields_and_verify_items_batch() -> None:
    cluster = _cluster_from_keys("oolka_inc42", cluster_id="oolka1")
    original = _oolka_item(cluster, amount="$999M", needs_review=False, review_reasons=["manual check"])
    verified = verify_item(original, cluster)
    assert verified.needs_review is True and verified.review_reasons == ["manual check", "amount not found in source"]
    assert verified.model_dump(exclude={"needs_review", "review_reasons"}) == original.model_dump(
        exclude={"needs_review", "review_reasons"}
    )

    hiring_bad = HiringItem(
        section="hiring", company="Oolka", stage="Series B", notable_roles=["AI Researcher"],
        apply_or_source_url="https://evil.example/apply", source_urls=[cluster.source_urls[0]],
        evidence_span="hiring AI research and engineering talent, developing its models", confidence=0.8,
    )
    batch = verify_items([original, hiring_bad], {"oolka1": cluster})
    assert len(batch) == 2 and "apply URL not in source" in batch[1].review_reasons
