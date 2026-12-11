from datetime import datetime, timezone
import json
import logging

from fastapi.testclient import TestClient
import httpx2
import openai
from openai import OpenAI
from pydantic import ValidationError
import pytest

from app.api.main import create_app
from app.connectors.base import Connector
from app.digest import render_json, render_markdown
from app.llm import openai_compat
from app.llm.base import LLMClient, LLMResponse
from app.llm.extract import run_extraction
from app.llm.openai_compat import OpenAICompatClient
from app.models import RawItem
from app.pipeline.run import run_digest
from app.schemas import FundraisingItem, HiringItem
from app.storage.db import DigestStore

_NOW = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)
_TOPICS = [
    ("AlphaCloud", "cloud compiler optimization distributed kernels"),
    ("BetaBio", "genomic sequencing protein folding therapeutics"),
    ("GammaGrid", "battery microgrid solar inverters dispatch"),
    ("DeltaShip", "maritime container routing customs freight"),
    ("EpsilonEd", "adaptive math tutoring classroom grading"),
    ("ZetaSec", "kubernetes runtime container firewall telemetry"),
    ("EtaAgro", "precision irrigation soil nitrogen drones"),
]


def _sdk_client(handler) -> OpenAI:
    http_client = openai.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return OpenAI(api_key="sk-secret-key", base_url="https://api.example/v1", max_retries=0, http_client=http_client)


def _completion_payload(content: str) -> dict:
    return {
        "id": "chatcmpl-1", "object": "chat.completion", "created": 1733800000, "model": "openai/gpt-oss-20b",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100},
    }


def _make_items(count: int) -> list[RawItem]:
    return [
        RawItem(
            title=f"{_TOPICS[i][0]} launches new product update",
            url=f"https://example.com/s/{i}", source_name="TC",
            clean_text=f"{_TOPICS[i][0]} builds {_TOPICS[i][1]} platforms for enterprise teams. " * 3,
            fetched_at=_NOW, published_at=_NOW,
        )
        for i in range(count)
    ]


class _StubConnector(Connector):
    def __init__(self, items: list[RawItem]) -> None:
        self._items = items

    def fetch(self) -> list[RawItem]:
        return list(self._items)


class _SequenceClient(LLMClient):
    def __init__(self, steps: list[object]) -> None:
        self._steps = list(steps)
        self.calls = 0

    def complete(self, system: str, user: str, json_schema: dict) -> LLMResponse:
        step = self._steps[self.calls]
        self.calls += 1
        if isinstance(step, Exception):
            raise step
        return LLMResponse(text=str(step), input_tokens=40, output_tokens=20, latency_seconds=0.05)


def test_null_lists_parse_as_empty_and_extra_still_forbidden() -> None:
    base = {"source_urls": ["https://example.com/a"], "evidence_span": "Raised $5M seed funding in December.", "confidence": 0.9}
    fund = FundraisingItem.model_validate({**base, "section": "fundraising", "company": "Acme", "investors": None, "summary": "Acme raised $5M."})
    hire = HiringItem.model_validate({**base, "section": "hiring", "company": "Acme", "notable_roles": None})
    assert fund.investors == [] and hire.notable_roles == []
    with pytest.raises(ValidationError):
        FundraisingItem.model_validate({**base, "section": "fundraising", "company": "Acme", "investors": None, "summary": "S", "unexpected": 1})


def test_two_connection_errors_then_success_retries_with_2s_4s_and_never_logs_key(monkeypatch, caplog) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(openai_compat.time, "sleep", sleeps.append)
    attempts = {"n": 0}

    def handler(request: httpx2.Request) -> httpx2.Response:
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise httpx2.ConnectError("network down", request=request)
        return httpx2.Response(200, json=_completion_payload('{"relevant": false, "reason": "ok", "item": null}'))

    with caplog.at_level(logging.WARNING):
        resp = OpenAICompatClient(client=_sdk_client(handler)).complete("sys", "usr", {})
    assert attempts["n"] == 3 and sleeps == [2.0, 4.0] and '"relevant": false' in resp.text
    assert "sk-secret-key" not in caplog.text and "Authorization" not in caplog.text


def test_groq_400_failed_to_falls_through_to_run_extraction_retry() -> None:
    attempts = {"n": 0}
    valid = json.dumps({"relevant": False, "reason": "Not startup news.", "item": None})

    def handler(request: httpx2.Request) -> httpx2.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx2.Response(400, json={"error": {"message": "Failed to validate JSON."}})
        return httpx2.Response(200, json=_completion_payload(valid))

    result, usage = run_extraction(OpenAICompatClient(client=_sdk_client(handler)), "sys", "usr", ["https://example.com"])
    assert attempts["n"] == 2 and result is not None and result.relevant is False
    assert usage.calls == 2 and usage.retries == 1 and usage.provider_failed is False


def test_circuit_breaker_stops_after_5_and_honest_status_and_ui(tmp_path) -> None:
    client = _SequenceClient([ConnectionError("offline")] * 7)
    store = DigestStore(tmp_path / "breaker.db")
    saved = run_digest(store, connectors=[_StubConnector(_make_items(7))], llm_client=client, now=_NOW)

    assert client.calls == 5 and saved["status"] == "partial"
    assert saved["stop_reason"] == "provider_unreachable"
    assert saved["extraction_failures"] == 5 and saved["clusters_skipped"] == 2

    md = render_markdown(saved)
    assert "Extraction failures: 5, skipped: 2" in md and "Stop reason: provider_unreachable" in md
    assert render_json(saved)["stop_reason"] == "provider_unreachable"
    html = TestClient(create_app(store=store)).get("/").text
    assert "partial" in html and "Extraction failures: 5, skipped: 2" in html and "Stop reason: provider_unreachable" in html


def test_success_between_failures_resets_counter_and_clean_run_completed(tmp_path) -> None:
    irrel = json.dumps({"relevant": False, "reason": "Opinion post.", "item": None})
    mixed = _SequenceClient([ConnectionError("down")] * 3 + [irrel] + [ConnectionError("down")] * 3)
    store = DigestStore(tmp_path / "runs.db")
    partial = run_digest(store, connectors=[_StubConnector(_make_items(7))], llm_client=mixed, now=_NOW)
    assert mixed.calls == 7 and partial["status"] == "partial" and partial["stop_reason"] == ""
    assert partial["extraction_failures"] == 6 and partial["clusters_skipped"] == 0

    clean = run_digest(store, connectors=[_StubConnector(_make_items(2))], llm_client=_SequenceClient([irrel, irrel]), now=_NOW)
    assert clean["status"] == "completed" and clean["extraction_failures"] == 0
