from collections import deque
import logging
import time
from typing import Any

from openai import APIConnectionError, APITimeoutError, APIStatusError, OpenAI, RateLimitError

from app.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_TPM_LIMIT
from app.llm.base import LLMClient, LLMResponse

logger = logging.getLogger(__name__)

_MAX_RETRIES = 2
_RETRY_BACKOFFS = (2.0, 4.0)


def _parse_retry_after(exc: RateLimitError, attempt: int) -> float:
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    raw = headers.get("retry-after")
    if raw is not None:
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            pass
    return _RETRY_BACKOFFS[min(attempt, len(_RETRY_BACKOFFS) - 1)]


class OpenAICompatClient(LLMClient):
    """OpenAI-compatible chat completions client (Groq by default) with 429/5xx retry and TPM throttle."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        tpm_limit: int | None = None,
        client: OpenAI | None = None,
    ) -> None:
        self.model = model or LLM_MODEL
        self.tpm_limit = LLM_TPM_LIMIT if tpm_limit is None else tpm_limit
        # Disable SDK-level retries so our 429 retry-after / backoff logic stays authoritative.
        self._client = client or OpenAI(
            api_key=LLM_API_KEY if api_key is None else api_key,
            base_url=base_url or LLM_BASE_URL,
            max_retries=0,
        )
        self._token_window: deque[tuple[float, int]] = deque()

    def _throttle_if_needed(self, est_tokens: int) -> None:
        if self.tpm_limit <= 0:
            return
        now = time.monotonic()
        while self._token_window and now - self._token_window[0][0] >= 60.0:
            self._token_window.popleft()
        used = sum(tok for _, tok in self._token_window)
        if self._token_window and used + est_tokens > self.tpm_limit:
            wait_s = max(0.0, 60.0 - (now - self._token_window[0][0]))
            if wait_s > 0:
                logger.info("TPM throttle: sleeping %.2fs (window=%d/%d)", wait_s, used, self.tpm_limit)
                time.sleep(wait_s)
            now = time.monotonic()
            while self._token_window and now - self._token_window[0][0] >= 60.0:
                self._token_window.popleft()

    def complete(self, system: str, user: str, json_schema: dict[str, Any]) -> LLMResponse:
        est_tokens = len(system + user) // 4
        self._throttle_if_needed(est_tokens)

        started = time.monotonic()
        for attempt in range(_MAX_RETRIES + 1):
            try:
                resp = self._client.chat.completions.create(
                    model=self.model,
                    temperature=0.0,
                    response_format={"type": "json_object"},
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                )
                latency = time.monotonic() - started
                in_tok = resp.usage.prompt_tokens if resp.usage else 0
                out_tok = resp.usage.completion_tokens if resp.usage else 0
                self._token_window.append((time.monotonic(), in_tok + out_tok))
                text = (resp.choices[0].message.content or "") if resp.choices else ""
                return LLMResponse(
                    text=text,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_seconds=latency,
                )
            except (APITimeoutError, APIConnectionError, TimeoutError, ConnectionError) as exc:
                if attempt >= _MAX_RETRIES:
                    raise
                delay = _RETRY_BACKOFFS[attempt]
                logger.warning("LLM connection/timeout error (%s); retrying in %.1fs", type(exc).__name__, delay)
                time.sleep(delay)
            except RateLimitError as exc:
                if attempt >= _MAX_RETRIES:
                    raise
                delay = _parse_retry_after(exc, attempt)
                logger.warning("Rate limited (429); retrying in %.2fs", delay)
                time.sleep(delay)
            except APIStatusError as exc:
                # Only 5xx is retried; 4xx (including Groq HTTP 400 "Failed to...") surfaces immediately.
                if exc.status_code < 500 or attempt >= _MAX_RETRIES:
                    raise
                delay = _RETRY_BACKOFFS[attempt]
                logger.warning("LLM HTTP %d; retrying in %.1fs", exc.status_code, delay)
                time.sleep(delay)

        raise RuntimeError("Unreachable retry exit")
