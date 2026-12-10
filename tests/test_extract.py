import json

import pytest

from app.llm.base import MockLLM
from app.llm.cost import estimate_cost
from app.llm.extract import run_extraction
from app.schemas import FundraisingItem

URL = "https://example.com/oolka"


def _valid_fundraising_json() -> str:
    return json.dumps({
        "relevant": True,
        "reason": "Startup funding announcement.",
        "item": {
            "section": "fundraising",
            "company": "Oolka",
            "round": "Series B",
            "amount": "$45M",
            "investors": ["Bessemer Venture Partners"],
            "summary": "Oolka raised $45M in Series B.",
            "source_urls": [URL],
            "evidence_span": "Oolka raises $45M in Series B",
            "confidence": 0.94,
        },
    })


def test_valid_first_answer_succeeds_without_retry() -> None:
    canned = _valid_fundraising_json()
    client = MockLLM([canned], latency_seconds=0.25)

    result, usage = run_extraction(client, system="sys", user="article text", allowed_urls=[URL])

    assert result is not None
    assert isinstance(result.item, FundraisingItem)
    assert usage.calls == 1
    assert usage.retries == 0
    assert usage.input_tokens == len("sysarticle text") // 4
    assert usage.output_tokens == len(canned) // 4
    assert usage.latency_seconds == pytest.approx(0.25)
    assert usage.estimated_cost_usd == pytest.approx(estimate_cost(usage.input_tokens, usage.output_tokens))


def test_invalid_json_then_valid_retries_once_and_sums_usage() -> None:
    bad_json = "{not valid json"
    good_json = _valid_fundraising_json()
    client = MockLLM([bad_json, good_json], latency_seconds=0.15)

    result, usage = run_extraction(client, system="sys", user="extract this", allowed_urls=[URL])

    assert result is not None
    assert usage.calls == 2
    assert usage.retries == 1
    assert len(client.calls) == 2
    assert "Your previous answer was invalid:" in client.calls[1]["user"]

    expected_in = (len("sysextract this") // 4) + (len("sys" + client.calls[1]["user"]) // 4)
    expected_out = (len(bad_json) // 4) + (len(good_json) // 4)
    assert usage.input_tokens == expected_in
    assert usage.output_tokens == expected_out
    assert usage.latency_seconds == pytest.approx(0.30)


def test_two_invalid_answers_returns_none_without_raising() -> None:
    bad_url_json = json.dumps({
        "relevant": True,
        "reason": "Funding",
        "item": {
            "section": "fundraising",
            "company": "Oolka",
            "summary": "Raised $45M.",
            "source_urls": ["https://wrong.example/bad"],
            "evidence_span": "Oolka raised $45M in Series B funding",
            "confidence": 0.9,
        },
    })
    client = MockLLM(["broken json", bad_url_json], latency_seconds=0.1)

    result, usage = run_extraction(client, system="sys", user="prompt", allowed_urls=[URL])

    assert result is None
    assert usage.calls == 2
    assert usage.retries == 1
    assert "Your previous answer was invalid:" in client.calls[1]["user"]


def test_fenced_json_answer_parses() -> None:
    fenced = f"```json\n{_valid_fundraising_json()}\n```"
    client = MockLLM([fenced])

    result, usage = run_extraction(client, system="sys", user="prompt", allowed_urls=[URL])

    assert result is not None
    assert result.item is not None
    assert result.item.company == "Oolka"
    assert usage.retries == 0


def test_estimate_cost_math() -> None:
    assert estimate_cost(1_000_000, 1_000_000) == pytest.approx(0.53)
    assert estimate_cost(250_000, 500_000) == pytest.approx(0.2225)
    assert estimate_cost(0, 0) == 0.0
