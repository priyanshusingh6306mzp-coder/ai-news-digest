from datetime import datetime, timezone
import json

import httpx2
import openai
from openai import AuthenticationError, OpenAI
import pytest

from app.extraction_pipeline import extract_all
from app.llm import openai_compat
from app.llm.base import MockLLM
from app.llm.extract import run_extraction
from app.llm.openai_compat import OpenAICompatClient
from app.models import RawItem, StoryCluster


def _sdk_client(handler) -> OpenAI:
    http_client = openai.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return OpenAI(api_key="test-key", base_url="https://api.example/v1", max_retries=0, http_client=http_client)


def _chat_completion_payload(content: str, prompt_tokens: int = 120, completion_tokens: int = 45) -> dict:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1733800000,
        "model": "openai/gpt-oss-20b",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens},
    }


def test_openai_compat_parses_response_and_usage() -> None:
    captured: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx2.Response(200, json=_chat_completion_payload('{"relevant": false, "reason": "off", "item": null}', 210, 35))

    client = OpenAICompatClient(model="openai/gpt-oss-20b", client=_sdk_client(handler))
    resp = client.complete("system prompt", "user prompt", {"type": "object"})

    assert captured["body"]["model"] == "openai/gpt-oss-20b"
    assert captured["body"]["temperature"] == 0.0
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert resp.text == '{"relevant": false, "reason": "off", "item": null}'
    assert resp.input_tokens == 210
    assert resp.output_tokens == 35
    assert resp.latency_seconds >= 0.0


def test_openai_compat_retries_429_with_retry_after_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(openai_compat.time, "sleep", sleeps.append)
    calls = {"n": 0}

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx2.Response(429, headers={"retry-after": "1.5"}, json={"error": {"message": "rate limit"}})
        return httpx2.Response(200, json=_chat_completion_payload('{"ok": true}', 50, 10))

    client = OpenAICompatClient(model="openai/gpt-oss-20b", client=_sdk_client(handler))
    resp = client.complete("sys", "usr", {})

    assert calls["n"] == 2
    assert sleeps == [1.5]
    assert resp.text == '{"ok": true}'
    assert resp.input_tokens == 50


def test_budget_guard_stops_loop_cleanly_and_records_run_stats() -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    clusters = []
    for idx in range(3):
        item = RawItem(
            title=f"Startup {idx} raises $10M",
            url=f"https://example.com/{idx}",
            source_name="Feed",
            clean_text=f"Startup {idx} raised $10M in Series A funding from Sequoia Capital. " * 3,
            fetched_at=now,
            published_at=now,
        )
        clusters.append(StoryCluster(cluster_id=f"c{idx}", primary_item=item, items=[item], source_urls=[item.url], published_at=now))

    irrel = json.dumps({"relevant": False, "reason": "Skipped for budget test.", "item": None})
    client = MockLLM([irrel, irrel, irrel])
    stories, stats = extract_all(clusters, client, now=now, max_tokens_per_run=100)

    assert stories == []
    assert stats.budget_exhausted is True
    assert len(client.calls) == 1
    assert stats.llm_calls == 1


def test_non_retryable_error_surfaces_and_run_extraction_handles_cleanly() -> None:
    calls = {"n": 0}

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls["n"] += 1
        return httpx2.Response(401, json={"error": {"message": "invalid api key"}})

    client = OpenAICompatClient(model="openai/gpt-oss-20b", client=_sdk_client(handler))
    with pytest.raises(AuthenticationError):
        client.complete("sys", "usr", {})
    assert calls["n"] == 1

    result, usage = run_extraction(client, "sys", "usr", ["https://example.com/a"])
    assert result is None
    assert usage.calls == 0
    assert calls["n"] == 2
