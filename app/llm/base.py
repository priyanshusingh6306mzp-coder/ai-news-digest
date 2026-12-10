from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel


class LLMResponse(BaseModel):
    text: str
    input_tokens: int
    output_tokens: int
    latency_seconds: float


class LLMClient(ABC):
    @abstractmethod
    def complete(self, system: str, user: str, json_schema: dict[str, Any]) -> LLMResponse:
        """Send a structured completion request and return raw response text + metrics."""


class MockLLM(LLMClient):
    """Deterministic in-memory LLM double that records calls and returns canned responses."""

    def __init__(self, responses: Sequence[str], latency_seconds: float = 0.01) -> None:
        self._responses = list(responses)
        self._latency_seconds = latency_seconds
        self.calls: list[dict[str, Any]] = []

    def complete(self, system: str, user: str, json_schema: dict[str, Any]) -> LLMResponse:
        self.calls.append({"system": system, "user": user, "json_schema": json_schema})
        if not self._responses:
            raise RuntimeError("MockLLM ran out of canned responses")
        text = self._responses.pop(0)
        return LLMResponse(
            text=text,
            input_tokens=len(system + user) // 4,
            output_tokens=len(text) // 4,
            latency_seconds=self._latency_seconds,
        )
