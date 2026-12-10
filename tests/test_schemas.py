import json

from pydantic import ValidationError
import pytest

from app.schemas import (
    ExtractionResult,
    FundraisingItem,
    HiringItem,
    SpotlightItem,
    TalentMoveItem,
)

URL = "https://example.com/story"
EVIDENCE = "Acme raised $10M in a Series A round led by Sequoia"


def _item(section: str, **fields: object) -> dict:
    return {"section": section, "source_urls": [URL], "evidence_span": EVIDENCE, "confidence": 0.9, **fields}


@pytest.mark.parametrize(
    "item_payload,expected_cls",
    [
        (_item("fundraising", company="Oolka", round="Series B", amount="$45M",
               investors=["Bessemer Venture Partners"], summary="Oolka raised $45M in Series B."), FundraisingItem),
        (_item("talent_move", person="Puneet Kala", previous_role="VP Engineering at Foo",
               new_role="CTO at PhysicsWallah", summary="PhysicsWallah appointed Puneet Kala as CTO."), TalentMoveItem),
        (_item("hiring", company="Gamma Robotics", stage="Seed",
               notable_roles=["Founding Engineer", "ML Researcher"], apply_or_source_url=URL), HiringItem),
        (_item("spotlight", company="Curium", what_they_do="Helps brands track visibility on AI platforms.",
               why_it_matters="GEO tooling is growing alongside LLM search."), SpotlightItem),
    ],
)
def test_four_sections_parse_to_expected_classes(item_payload: dict, expected_cls: type) -> None:
    raw = json.dumps({"relevant": True, "reason": "Matches digest section.", "item": item_payload})
    result = ExtractionResult.model_validate_json(raw, context={"allowed_urls": [URL]})
    assert result.relevant is True
    assert isinstance(result.item, expected_cls)


def test_unknown_section_and_missing_source_urls_rejected() -> None:
    unknown_section = json.dumps({
        "relevant": True,
        "reason": "Test",
        "item": {
            "section": "acquisitions",
            "company": "Acme",
            "source_urls": [URL],
            "evidence_span": EVIDENCE,
            "confidence": 0.9,
        },
    })
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate_json(unknown_section)

    missing_urls = json.dumps({
        "relevant": True,
        "reason": "Test",
        "item": {
            "section": "spotlight",
            "company": "Acme",
            "what_they_do": "Builds tools",
            "why_it_matters": "Fast growth",
            "evidence_span": EVIDENCE,
            "confidence": 0.8,
        },
    })
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate_json(missing_urls)


def test_relevant_and_item_consistency_enforced() -> None:
    relevant_without_item = json.dumps({"relevant": True, "reason": "Looks good", "item": None})
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate_json(relevant_without_item)

    irrelevant_with_item = json.dumps({
        "relevant": False,
        "reason": "Off-topic",
        "item": {
            "section": "spotlight",
            "company": "Acme",
            "what_they_do": "Tools",
            "why_it_matters": "Growth",
            "source_urls": [URL],
            "evidence_span": EVIDENCE,
            "confidence": 0.7,
        },
    })
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate_json(irrelevant_with_item)

    valid_irrelevant = ExtractionResult.model_validate_json(
        json.dumps({"relevant": False, "reason": "Consumer gadget review", "item": None})
    )
    assert valid_irrelevant.relevant is False
    assert valid_irrelevant.item is None


def test_source_url_outside_allowed_urls_rejected() -> None:
    payload = json.dumps({
        "relevant": True,
        "reason": "Valid",
        "item": {
            "section": "spotlight",
            "company": "Acme",
            "what_they_do": "Tools",
            "why_it_matters": "Growth",
            "source_urls": ["https://hallucinated.example/fake"],
            "evidence_span": EVIDENCE,
            "confidence": 0.8,
        },
    })
    with pytest.raises(ValidationError, match=r"https://hallucinated\.example/fake"):
        ExtractionResult.model_validate_json(payload, context={"allowed_urls": [URL]})


def test_hardened_evidence_span_and_extra_forbid() -> None:
    for bad_span in ["", "               ", "Acme", "  Acme  "]:
        bad = json.dumps({"relevant": True, "reason": "ok", "item": _item("spotlight", company="Acme", what_they_do="Tools", why_it_matters="Growth", evidence_span=bad_span)})
        with pytest.raises(ValidationError):
            ExtractionResult.model_validate_json(bad)

    extra_on_item = json.dumps({"relevant": True, "reason": "ok", "item": _item("spotlight", company="Acme", what_they_do="Tools", why_it_matters="Growth", surprise="x")})
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate_json(extra_on_item)

    extra_on_outer = json.dumps({"relevant": False, "reason": "Off-topic", "item": None, "extra": 1})
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate_json(extra_on_outer)
